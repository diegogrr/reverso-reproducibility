use log::{LevelFilter, Log, Metadata, Record};
use quiceh::testing::{emit_flight, Pipe};
use std::cell::RefCell;
use std::collections::BTreeMap;

#[derive(Clone, Copy, Debug, PartialEq)]
pub enum Order {
    Ordered,
    Adjacent,
    HoldTail,
}

impl Order {
    pub fn from_env() -> Self {
        match std::env::var("ITEM3_ORDER").as_deref() {
            Ok("ordered") | Err(std::env::VarError::NotPresent) => Self::Ordered,
            Ok("adjacent") => Self::Adjacent,
            Ok("hold-tail") => Self::HoldTail,
            other => panic!("Unsupported ITEM3_ORDER: {:?}", other),
        }
    }

    pub fn apply<T>(self, flight: &mut [T]) {
        match self {
            Self::Ordered => (),
            Self::Adjacent => flight.swap(1, 2),
            Self::HoldTail => {
                let held = flight.len().saturating_sub(17);
                flight[held..].rotate_left(1);
            }
        }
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

fn check(config: &quiceh::Config, v3: bool, size: usize, four: bool, order: Order) {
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
        assert_eq!(e.frames.len(), 1, "each datagram must carry one data frame");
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
    let expected_gap = match order {
        Order::Ordered => 0,
        Order::Adjacent => 1,
        Order::HoldTail => 16.min(packets - 1),
    };
    assert_eq!(above_gap, expected_gap);
    let mut delivered = 0;
    let mut first_read = 0;
    if v3 {
        visit_stream(&mut pipe.client, size, |chunk| {
            if delivered == 0 { first_read = chunk.len(); }
            assert_eq!(chunk, &data[delivered..delivered + chunk.len()]);
            delivered += chunk.len();
        });
        assert_eq!(saved, restored);
        if four {
            assert_eq!(boundary, 0);
            assert_eq!(saved, expected_gap);
        }
    } else {
        let mut buf = vec![0; size];
        delivered = pipe.client.stream_recv(1, &mut buf).unwrap().0;
        first_read = delivered;
        assert_eq!(buf, data);
    }
    assert_eq!(delivered, size);
    let protocol = if v3 { "VReverso" } else { "v1" };
    println!("PILOT protocol={} order={:?} packets={} gap={} saved={} restored={} boundary={} first_read={} verified_bytes={}",
             protocol, order, packets, above_gap, saved, restored, boundary, first_read, delivered);
}

pub fn validate(v1: &quiceh::Config, v3: &quiceh::Config) {
    log::set_logger(&PilotLogger).unwrap();
    log::set_max_level(LevelFilter::Trace);
    for (size, four) in [(1024, true), (202_500, false)] {
        for (config, reverso) in [(v1, false), (v3, true)] {
            for order in [Order::Ordered, Order::Adjacent, Order::HoldTail] {
                check(config, reverso, size, four, order);
            }
        }
    }
}
