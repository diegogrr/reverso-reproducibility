// Item 3 of the UNIFESP project: out-of-order arrivals on the quiceh receive
// path. Shared by the timed suite (quic_item3.rs) and its functional
// validation, so both apply exactly the same arrival orders.
use log::{LevelFilter, Log, Metadata, Record};
use quiceh::testing::{emit_flight, Pipe};
use std::cell::RefCell;
use std::collections::BTreeMap;

/// Stream volume of every timed condition: the largest point of Figure 3.b.
pub const SERIES_SIZE: usize = 202_500;
/// In-order point that opens each timed run and is left out of the analysis.
pub const WARMUP_SIZE: usize = 13_500;

/// MAX_STREAM_FRAME_LENGTH in quiceh/src/stream/recv_buf.rs at afa5481.
const RUN_SAFE_LEN: usize = 1310;

/// Largest displacement, in packets, that every packet of the flight
/// tolerates. The suite emits the flight without acknowledgements, so its
/// first packets carry 1-byte packet numbers. VReverso keeps 6 bits of that
/// byte (packet.rs, decode_pkt_num_v3): a packet that arrives 31 or more
/// positions behind the largest one received decodes to the wrong number and
/// is dropped. QUIC v1 keeps 8 bits and tolerates 127.
const MAX_DISPLACEMENT: usize = 30;

/// Arrival order applied to a flight after emit_flight(), outside the timed
/// region. Positions depend only on the flight length, so every run, profile
/// and variant sees the same pattern.
#[derive(Clone, Copy, Debug, PartialEq)]
pub enum Order {
    /// The flight as emitted.
    Ordered,
    /// `count` windows of `hold + 1` packets, centred in equal slots of the
    /// flight. The first packet of each window arrives after the `hold`
    /// packets that follow it: `hold == 1` swaps two neighbours.
    Hold { count: usize, hold: usize },
    /// Consecutive blocks of `block` packets, each delivered in reverse.
    Reverse { block: usize },
}

impl Order {
    /// `ordered`, `swap-K` (K neighbour swaps), `hold-MxD` (M packets held
    /// back D positions each) or `rev-B` (every block of B reversed).
    pub fn parse(spec: &str) -> Self {
        let num = |s: &str| {
            s.parse::<usize>()
                .unwrap_or_else(|_| panic!("bad condition {:?}", spec))
        };
        let order = if spec == "ordered" {
            Self::Ordered
        } else if let Some(k) = spec.strip_prefix("swap-") {
            Self::Hold { count: num(k), hold: 1 }
        } else if let Some(rest) = spec.strip_prefix("hold-") {
            let (m, d) = rest
                .split_once('x')
                .unwrap_or_else(|| panic!("bad condition {:?}", spec));
            Self::Hold { count: num(m), hold: num(d) }
        } else if let Some(b) = spec.strip_prefix("rev-") {
            Self::Reverse { block: num(b) }
        } else {
            panic!("unknown condition {:?}", spec)
        };
        match order {
            Self::Ordered => (),
            Self::Hold { count, hold } => assert!(
                count > 0 && hold > 0 && hold <= MAX_DISPLACEMENT,
                "{}: needs at least one event and 1 to {} positions",
                spec,
                MAX_DISPLACEMENT
            ),
            Self::Reverse { block } => assert!(
                block >= 2 && block - 1 <= MAX_DISPLACEMENT,
                "{}: blocks of 2 to {} packets",
                spec,
                MAX_DISPLACEMENT + 1
            ),
        }
        order
    }

    pub fn apply<T>(self, flight: &mut [T]) {
        let n = flight.len();
        match self {
            Self::Ordered => (),
            Self::Hold { count, hold } => {
                let window = hold + 1;
                assert!(
                    count * window <= n,
                    "{:?} does not fit a flight of {} packets",
                    self,
                    n
                );
                for j in 0..count {
                    let (lo, hi) = (j * n / count, (j + 1) * n / count);
                    let start = lo + (hi - lo - window) / 2;
                    flight[start..start + window].rotate_left(1);
                }
            },
            Self::Reverse { block } => {
                for part in flight.chunks_mut(block) {
                    part.reverse();
                }
            },
        }
    }
}

/// A timed series: ITEM3_SERIES lists the conditions, comma-separated, and
/// ITEM3_FIRST names the variant measured first in each condition: v3, the
/// suite's original order, or v1.
pub struct Series {
    pub specs: Vec<String>,
    pub v1_first: bool,
}

impl Series {
    pub fn from_env() -> Option<Self> {
        let list = std::env::var("ITEM3_SERIES").ok()?;
        let specs: Vec<String> = list
            .split(',')
            .map(str::trim)
            .filter(|s| !s.is_empty())
            .map(String::from)
            .collect();
        assert!(!specs.is_empty(), "ITEM3_SERIES is empty");
        for spec in &specs {
            Order::parse(spec);
        }
        let v1_first = match std::env::var("ITEM3_FIRST").as_deref() {
            Ok("v1") => true,
            Ok("v3") | Err(std::env::VarError::NotPresent) => false,
            other => panic!("Unsupported ITEM3_FIRST: {:?}", other),
        };
        Some(Self { specs, v1_first })
    }

    /// The timed points: an in-order warm-up, then every condition.
    pub fn points(&self) -> Vec<(String, usize, Order)> {
        let mut points =
            vec![("warmup".to_string(), WARMUP_SIZE, Order::Ordered)];
        points.extend(
            self.specs
                .iter()
                .map(|s| (s.clone(), SERIES_SIZE, Order::parse(s))),
        );
        points
    }
}

// stream_peek borrows the front chunk. Consume it only when another chunk is
// needed, as the original benchmark keeps the last slice borrowed.
pub fn visit_stream(
    conn: &mut quiceh::Connection, size: usize, mut visit: impl FnMut(&[u8]),
) {
    let mut remaining = size;
    while remaining > 0 {
        let (chunk, n, _) = conn.stream_peek(1).unwrap();
        assert!(n > 0 && n <= remaining);
        visit(&chunk[..n]);
        remaining -= n;
        if remaining > 0 {
            conn.stream_consumed(1, n).unwrap();
        }
    }
}

#[derive(Default)]
struct PacketEvents {
    frames: Vec<(usize, usize)>,
    saved: usize,
    direct: usize,
    restored: usize,
    boundary: usize,
}

thread_local! {
    static EVENTS: RefCell<PacketEvents> = RefCell::new(PacketEvents::default());
}

struct PilotLogger;

impl Log for PilotLogger {
    fn enabled(&self, metadata: &Metadata<'_>) -> bool {
        metadata.target().starts_with("quiceh")
    }

    fn log(&self, record: &Record<'_>) {
        if !self.enabled(record.metadata()) {
            return;
        }
        let msg = record.args().to_string();
        EVENTS.with(|state| {
            let mut events = state.borrow_mut();
            if msg.starts_with("Not in order or multiplexed: attaching a copy") {
                events.saved += 1;
            } else if msg == "Recv in order. No copy needed" {
                events.direct += 1;
            } else if msg.starts_with("Packet wasn't received in order or was multiplexed;") {
                events.restored += 1;
            } else if msg.starts_with("We write accross two chunks:") {
                events.boundary += 1;
            } else if let Some((_, frame)) = msg.split_once(" rx frm ") {
                let mut fields = frame.split_whitespace();
                if matches!(fields.next(), Some("STREAM" | "STREAMV3"))
                    && fields.next() == Some("id=1")
                {
                    let off = fields.next().unwrap().strip_prefix("off=").unwrap().parse().unwrap();
                    let len = fields.next().unwrap().strip_prefix("len=").unwrap().parse().unwrap();
                    events.frames.push((off, len));
                }
            }
        });
    }

    fn flush(&self) {}
}

fn take_events() -> PacketEvents {
    EVENTS.with(|state| state.take())
}

/// Frames that RecvBuf::not_in_order sends to the copy branch (quiceh
/// afa5481, stream/recv_buf.rs). A frame above the contiguous offset is
/// copied unless it extends a run above the gap that already holds more than
/// RUN_SAFE_LEN bytes. Runs are keyed by their end offset, as in the receiver.
fn model_saved(arrivals: &[(usize, usize)], initial: usize) -> usize {
    let mut contiguous = initial;
    let mut runs: BTreeMap<usize, usize> = BTreeMap::new();
    let mut pending: BTreeMap<usize, usize> = BTreeMap::new();
    let mut saved = 0;
    for &(off, len) in arrivals {
        if off > contiguous {
            let run = runs.remove(&off);
            saved += usize::from(run.map_or(true, |r| r <= RUN_SAFE_LEN));
            runs.insert(off + len, run.unwrap_or(0) + len);
        }
        pending.insert(off, len);
        while let Some(n) = pending.remove(&contiguous) {
            contiguous += n;
        }
    }
    saved
}

fn check(config: &quiceh::Config, v3: bool, size: usize, four: bool, spec: &str) {
    let order = Order::parse(spec);
    let mut pipe: Pipe = Pipe::with_config(config).unwrap();
    pipe.handshake().unwrap();
    if v3 {
        pipe.server.stream_send(1, b"init", false).unwrap();
        pipe.advance().unwrap();
        assert_eq!(pipe.client.stream_peek(1).unwrap().0, b"init");
        pipe.client.stream_consumed(1, 4).unwrap();
    }
    let data: Vec<u8> = (0..size).map(|i| ((i * 31 + i / 251) % 251) as u8).collect();
    let mut flight = Vec::new();
    let send_size = if four { size / 4 } else { size };
    for part in data.chunks(send_size) {
        assert_eq!(pipe.server.stream_send(1, part, false).unwrap(), part.len());
        let packets = emit_flight(&mut pipe.server).unwrap();
        if four {
            assert_eq!(packets.len(), 1);
        }
        flight.extend(packets);
    }
    let packets = flight.len();
    order.apply(&mut flight);
    let initial = if v3 { 4 } else { 0 };
    let mut next = initial;
    let mut pending = BTreeMap::new();
    let mut above_gap = 0;
    let mut saved = 0;
    let mut restored = 0;
    let mut boundary = 0;
    let mut arrivals = Vec::new();
    take_events();
    for (mut pkt, si) in flight {
        let info = quiceh::RecvInfo { to: si.to, from: si.from };
        pipe.client.recv(&mut pkt, info).unwrap();
        let e = take_events();
        assert_eq!(e.frames.len(), 1, "{}: each datagram must carry one data frame", spec);
        let (off, len) = e.frames[0];
        assert!(len > 0 && off >= next);
        above_gap += usize::from(off > next);
        arrivals.push((off, len));
        assert!(pending.insert(off, len).is_none());
        while let Some(n) = pending.remove(&next) {
            next += n;
        }
        if v3 {
            assert_eq!(e.saved + e.direct, 1);
        }
        saved += e.saved;
        restored += e.restored;
        boundary += e.boundary;
    }
    assert!(pending.is_empty());
    assert_eq!(next, initial + size);
    let mut offsets = arrivals.clone();
    offsets.sort_unstable();
    let mut expected_arrivals = offsets;
    order.apply(&mut expected_arrivals);
    assert_eq!(arrivals, expected_arrivals);
    let mut delivered = 0;
    let mut first_read = 0;
    let model = if v3 {
        visit_stream(&mut pipe.client, size, |chunk| {
            if delivered == 0 { first_read = chunk.len(); }
            assert_eq!(chunk, &data[delivered..delivered + chunk.len()]);
            delivered += chunk.len();
        });
        let model = model_saved(&arrivals, initial);
        assert_eq!(saved, restored);
        assert_eq!(saved, model, "{}: copies differ from the receiver rule", spec);
        if four {
            assert_eq!(boundary, 0);
        }
        model.to_string()
    } else {
        let mut buf = vec![0; size];
        delivered = pipe.client.stream_recv(1, &mut buf).unwrap().0;
        first_read = delivered;
        assert_eq!(buf, data);
        "-".to_string()
    };
    assert_eq!(delivered, size);
    let protocol = if v3 { "VReverso" } else { "v1" };
    println!("PILOT protocol={} condition={} size={} packets={} gap={} saved={} model_saved={} restored={} boundary={} first_read={} verified_bytes={}",
             protocol, spec, size, packets, above_gap, saved, model, restored, boundary, first_read, delivered);
}

fn install_logger() {
    // A second call in the same process keeps the logger already installed.
    let _ = log::set_logger(&PilotLogger);
    log::set_max_level(LevelFilter::Trace);
}

/// Functional check of every condition of a timed series, run in the same
/// process before timing. The analysis takes g and f from these lines.
pub fn validate_series(v1: &quiceh::Config, v3: &quiceh::Config, specs: &[String]) {
    install_logger();
    for spec in specs {
        for (config, reverso) in [(v1, false), (v3, true)] {
            check(config, reverso, SERIES_SIZE, false, spec);
        }
    }
    // Back to the state of an untraced run before anything is timed.
    log::set_max_level(LevelFilter::Off);
}

pub fn validate(v1: &quiceh::Config, v3: &quiceh::Config) {
    install_logger();
    // Four 256-byte datagrams: arrival orders 1234, 1324 and 2341.
    for spec in ["ordered", "swap-1", "hold-1x3"] {
        for (config, reverso) in [(v1, false), (v3, true)] {
            check(config, reverso, 1024, true, spec);
        }
    }
    let specs = match Series::from_env() {
        Some(series) => series.specs,
        None => ["ordered", "swap-1", "hold-1x16"].map(String::from).to_vec(),
    };
    validate_series(v1, v3, &specs);
}
