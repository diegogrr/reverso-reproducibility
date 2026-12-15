// Item 3 of the UNIFESP project. Derived from quiceh/benches/quic_benchmarks.rs
// at afa5481 (Figure 3.b of Rochet, 2025); the image keeps the diff against
// the original in /opt/item3-vs-quic_benchmarks.diff. Changes: the reader
// offers every byte of the stream to the application, the flight can be
// reordered outside the timed region, and ITEM3_SERIES/ITEM3_FIRST select the
// conditions and the variant measured first. Without ITEM3_SERIES the suite
// keeps the original sizes, names and order, all in order (control mode).
// With ITEM3_ROUNDS it leaves Criterion aside and interleaves conditions and
// variants round by round (see interleaved()).
mod bench_util;
#[path = "item3/pilot.rs"]
mod pilot;
use bench_util::*;
use cpu_time::ProcessTime;
use criterion::black_box;
use criterion::criterion_group;
use criterion::criterion_main;
use criterion::BatchSize;
use criterion::BenchmarkGroup;
use criterion::BenchmarkId;
use criterion::Criterion;
use criterion::Throughput;
use quiceh::testing::Pipe;

const MAX_DATAGRAM_SIZE: usize = 1350;
const MAX_RCV_BUF_SIZE: usize = 212992;

fn bench_v1_receive(
    pipe: &mut Pipe, flight: &mut Vec<(Vec<u8>, quiceh::SendInfo)>,
    buf: &mut [u8],
) {
    for &mut (ref mut pkt, ref mut si) in flight.iter_mut() {
        let info = quiceh::RecvInfo {
            to: si.to,
            from: si.from,
        };
        pipe.client.recv(pkt, info).unwrap();
    }
    let (read, _) = pipe.client.stream_recv(1, buf).unwrap();
    assert_eq!(read, buf.len());

    black_box(buf);
}

fn bench_v3_receive(
    pipe: &mut Pipe, flight: &mut Vec<(Vec<u8>, quiceh::SendInfo)>,
    size: usize,
) {
    for &mut (ref mut pkt, ref mut si) in flight.iter_mut() {
        let info = quiceh::RecvInfo {
            to: si.to,
            from: si.from,
        };
        pipe.client.recv(pkt, info).unwrap();
    }
    pilot::visit_stream(&mut pipe.client, size, |bytes| {
        black_box(bytes);
    });
}

// We only Micro-benchmark processing the QUIC packets and emitting them
// to the application through the stream_recv() call in V1 or the
// stream_peek() call in V3. We do this for a full cwnd.
fn bench_v3(
    group: &mut BenchmarkGroup<'_, CPUTime>, config: &quiceh::Config,
    label: &str, size: usize, order: pilot::Order,
) {
    let sendbuf = vec![0u8; size];
    group.bench_with_input(
        BenchmarkId::new("Quic_V3_Recv_Path", label),
        &sendbuf,
        |b, sendbuf| {
            b.iter_batched_ref(
                || {
                    let mut pipe_v3 = Pipe::with_config(config).unwrap();
                    pipe_v3.handshake().unwrap();
                    // designed to avoid having the receiver's buffer being
                    // initialized as part of the benchmark.
                    pipe_v3.server.stream_send(1, b"init", false).unwrap();
                    pipe_v3.advance().unwrap();
                    pipe_v3.client.stream_peek(1).unwrap();
                    pipe_v3.client.stream_consumed(1, 4).unwrap();
                    pipe_v3.server.stream_send(1, sendbuf, false).unwrap();
                    let mut flight =
                        quiceh::testing::emit_flight(&mut pipe_v3.server)
                            .unwrap();
                    order.apply(&mut flight);
                    (pipe_v3, flight)
                },
                |(ref mut pipe, flight)| bench_v3_receive(pipe, flight, size),
                BatchSize::SmallInput,
            )
        },
    );
}

fn bench_v1(
    group: &mut BenchmarkGroup<'_, CPUTime>, config: &quiceh::Config,
    label: &str, size: usize, order: pilot::Order,
) {
    let sendbuf = vec![0u8; size];
    group.bench_with_input(
        BenchmarkId::new("Quic_V1_Recv_path", label),
        &sendbuf,
        |b, sendbuf| {
            // recv buffer initialization
            let mut buf = vec![0; MAX_RCV_BUF_SIZE];
            b.iter_batched_ref(
                || {
                    let mut pipe_v1 = Pipe::with_config(config).unwrap();
                    pipe_v1.handshake().unwrap();
                    pipe_v1.server.stream_send(1, sendbuf, false).unwrap();
                    let mut flight =
                        quiceh::testing::emit_flight(&mut pipe_v1.server)
                            .unwrap();
                    order.apply(&mut flight);
                    (pipe_v1, flight)
                },
                |(ref mut pipe, flight)| {
                    bench_v1_receive(pipe, flight, &mut buf[..size])
                },
                BatchSize::SmallInput,
            )
        },
    );
}

/// One untimed setup and one timed flight of VReverso, as in bench_v3.
fn time_v3(
    config: &quiceh::Config, sendbuf: &[u8], size: usize, order: pilot::Order,
) -> u128 {
    let mut pipe = Pipe::with_config(config).unwrap();
    pipe.handshake().unwrap();
    pipe.server.stream_send(1, b"init", false).unwrap();
    pipe.advance().unwrap();
    pipe.client.stream_peek(1).unwrap();
    pipe.client.stream_consumed(1, 4).unwrap();
    pipe.server.stream_send(1, sendbuf, false).unwrap();
    let mut flight = quiceh::testing::emit_flight(&mut pipe.server).unwrap();
    order.apply(&mut flight);
    let start = ProcessTime::now();
    bench_v3_receive(&mut pipe, &mut flight, size);
    let ns = start.elapsed().as_nanos();
    drop((pipe, flight));
    ns
}

/// One untimed setup and one timed flight of QUIC v1, as in bench_v1.
fn time_v1(
    config: &quiceh::Config, sendbuf: &[u8], buf: &mut [u8],
    order: pilot::Order,
) -> u128 {
    let mut pipe = Pipe::with_config(config).unwrap();
    pipe.handshake().unwrap();
    pipe.server.stream_send(1, sendbuf, false).unwrap();
    let mut flight = quiceh::testing::emit_flight(&mut pipe.server).unwrap();
    order.apply(&mut flight);
    let start = ProcessTime::now();
    bench_v1_receive(&mut pipe, &mut flight, buf);
    let ns = start.elapsed().as_nanos();
    drop((pipe, flight));
    ns
}

/// Interleaved mode (ITEM3_ROUNDS). The Criterion suite measures each
/// benchmark in a block of about a minute, so a change of the machine's state
/// between blocks (the CPU frequency cannot be pinned here) moves whole
/// conditions. Here every round times one flight of every condition with
/// each variant, in an order shuffled with a generator seeded by ITEM3_SEED,
/// and slow drift falls on every condition alike. Setup, timed code and
/// clock (process CPU time, the CPUTime of bench_util) are those of the
/// Criterion benchmarks above. Each drawn slot runs ITEM3_REPEAT flights
/// back to back: the first follows another condition or variant, like a
/// receiver busy with other work, and the last follows flights of its own,
/// as in Criterion, which repeats one benchmark thousands of times. One line
/// per flight goes to ITEM3_OUT.
fn interleaved(
    config_v1: &quiceh::Config, config_v3: &quiceh::Config, specs: &[String],
    rounds: usize, repeat: usize, by_variant: bool, seed: u64, out: &str,
) {
    use std::io::Write;
    let size = pilot::SERIES_SIZE;
    let sendbuf = vec![0u8; size];
    let mut buf = vec![0; MAX_RCV_BUF_SIZE];
    let orders: Vec<pilot::Order> =
        specs.iter().map(|s| pilot::Order::parse(s)).collect();
    let mut slots: Vec<(usize, bool)> =
        (0..specs.len()).flat_map(|c| [(c, false), (c, true)]).collect();
    let mut state = seed.max(1);
    let mut next = move || {
        // xorshift64*
        state ^= state >> 12;
        state ^= state << 25;
        state ^= state >> 27;
        state.wrapping_mul(0x2545_F491_4F6C_DD1D)
    };
    let mut file =
        std::io::BufWriter::new(std::fs::File::create(out).unwrap());
    writeln!(file, "rodada,posicao,repeticao,condicao,variante,ns").unwrap();
    for round in 0..rounds {
        // Fisher-Yates shuffle of every slot (ITEM3_GROUP=misto), or of the
        // conditions within one block per variant, the blocks in a drawn
        // order (ITEM3_GROUP=variante): flights of one variant then follow
        // flights of the same variant, as in Criterion, and the other
        // variant's allocations meet them only at the block boundary.
        for i in (1..slots.len()).rev() {
            slots.swap(i, (next() % (i as u64 + 1)) as usize);
        }
        if by_variant {
            let v1_first = next() & 1 == 1;
            slots.sort_by_key(|&(_, v1)| v1 != v1_first);
        }
        for (pos, &(c, v1)) in slots.iter().enumerate() {
            let name = if v1 { "v1" } else { "VReverso" };
            for rep in 0..repeat {
                let ns = if v1 {
                    time_v1(config_v1, &sendbuf, &mut buf[..size], orders[c])
                } else {
                    time_v3(config_v3, &sendbuf, size, orders[c])
                };
                writeln!(file, "{},{},{},{},{},{}", round, pos, rep, specs[c], name, ns)
                    .unwrap();
            }
        }
        if (round + 1) % 500 == 0 {
            println!("ITEM3 rodada {}/{}", round + 1, rounds);
        }
    }
    file.flush().unwrap();
}

/// The suite's original points: every size of Figure 3.b, in order.
fn control_points() -> Vec<(String, usize, pilot::Order)> {
    let mut steps: Vec<usize> = (10 * MAX_DATAGRAM_SIZE..50 * MAX_DATAGRAM_SIZE)
        .step_by(5 * MAX_DATAGRAM_SIZE)
        .collect();
    let secondsteps: Vec<usize> = (50 * MAX_DATAGRAM_SIZE..MAX_RCV_BUF_SIZE)
        .step_by(20 * MAX_DATAGRAM_SIZE)
        .collect();
    steps.extend(secondsteps);
    steps
        .into_iter()
        .map(|s| (s.to_string(), s, pilot::Order::Ordered))
        .collect()
}

fn criterion_benchmark(c: &mut Criterion<CPUTime>) {
    let mut config_v1 = quiceh::Config::new(quiceh::PROTOCOL_VERSION_V1).unwrap();
    let mut config_v3 =
        quiceh::Config::new(quiceh::PROTOCOL_VERSION_VREVERSO).unwrap();

    config_v1
        .load_cert_chain_from_pem_file("examples/cert.crt")
        .unwrap();
    config_v1
        .load_priv_key_from_pem_file("examples/cert.key")
        .unwrap();
    config_v1
        .set_application_protos(&[b"proto1", b"proto2"])
        .unwrap();
    config_v1.set_max_recv_udp_payload_size(MAX_DATAGRAM_SIZE);
    config_v1.set_max_send_udp_payload_size(MAX_DATAGRAM_SIZE);
    config_v1.set_initial_max_data(10_000_000_000);
    config_v1.set_max_stream_window(25_165_824);
    config_v1.set_initial_max_stream_data_uni(10_000_000_000);
    config_v1.set_initial_max_streams_bidi(10_000_000_000);
    config_v1.set_initial_max_stream_data_bidi_local(10_000_000_000);
    config_v1.set_initial_max_stream_data_bidi_remote(10_000_000_000);
    config_v1.set_initial_congestion_window_packets(1_000_000);
    config_v1.verify_peer(false);

    config_v3
        .load_cert_chain_from_pem_file("examples/cert.crt")
        .unwrap();
    config_v3
        .load_priv_key_from_pem_file("examples/cert.key")
        .unwrap();
    config_v3
        .set_application_protos(&[b"proto1", b"proto2"])
        .unwrap();
    config_v3.set_max_recv_udp_payload_size(MAX_DATAGRAM_SIZE);
    config_v3.set_max_send_udp_payload_size(MAX_DATAGRAM_SIZE);
    config_v3.set_initial_max_data(10_000_000_000);
    config_v3.set_max_stream_window(25_165_824);
    config_v3.set_initial_max_stream_data_uni(10_000_000_000);
    config_v3.set_initial_max_streams_bidi(10_000_000_000);
    config_v3.set_initial_max_stream_data_bidi_local(10_000_000_000);
    config_v3.set_initial_max_stream_data_bidi_remote(10_000_000_000);
    config_v3.set_initial_congestion_window_packets(1_000_000);
    config_v3.verify_peer(false);

    if std::env::var_os("ITEM3_VALIDATE").is_some() {
        pilot::validate(&config_v1, &config_v3);
        return;
    }

    if let Ok(rounds) = std::env::var("ITEM3_ROUNDS") {
        let series = pilot::Series::from_env()
            .expect("ITEM3_ROUNDS needs ITEM3_SERIES");
        let seed: u64 = std::env::var("ITEM3_SEED")
            .expect("ITEM3_ROUNDS needs ITEM3_SEED")
            .parse()
            .unwrap();
        let out = std::env::var("ITEM3_OUT").expect("ITEM3_ROUNDS needs ITEM3_OUT");
        let repeat: usize = std::env::var("ITEM3_REPEAT")
            .map(|r| r.parse().unwrap())
            .unwrap_or(1);
        let by_variant = match std::env::var("ITEM3_GROUP").as_deref() {
            Ok("variante") => true,
            Ok("misto") | Err(_) => false,
            Ok(other) => panic!("ITEM3_GROUP must be variante or misto: {}", other),
        };
        // Same binary and run: the counts behind g and f come first.
        pilot::validate_series(&config_v1, &config_v3, &series.specs);
        interleaved(
            &config_v1,
            &config_v3,
            &series.specs,
            rounds.parse().unwrap(),
            repeat,
            by_variant,
            seed,
            &out,
        );
        return;
    }

    let (name, points, v1_first) = match pilot::Series::from_env() {
        Some(series) => {
            // Same binary and run: the counts behind g and f come first.
            pilot::validate_series(&config_v1, &config_v3, &series.specs);
            ("Item3_Recv_path", series.points(), series.v1_first)
        },
        None => ("Quiche_Recv_path", control_points(), false),
    };

    let mut group = c.benchmark_group(name);
    for (label, size, order) in points {
        group.throughput(Throughput::Bytes(size as u64));
        let v1_order = if v1_first { [true, false] } else { [false, true] };
        for v1 in v1_order {
            if v1 {
                bench_v1(&mut group, &config_v1, &label, size, order);
            } else {
                bench_v3(&mut group, &config_v3, &label, size, order);
            }
        }
    }
    group.finish();
}

criterion_group! {
    name = quicv1_vs_quicv3;
    config = Criterion::default()
        //.with_profiler(PProfProfiler::new(100, Output::Flamegraph(None)))
        .measurement_time(std::time::Duration::from_secs(1))
        .with_measurement(CPUTime)
        .sample_size(5000);
    targets = criterion_benchmark
}

criterion_main!(quicv1_vs_quicv3);
