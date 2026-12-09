//! Every value the library accepts survives encode then decode, on every address it can build.

use zerodsp::{BANDS, CHANNELS, Channel, Command, Error, Param, Seq};

fn channels() -> impl Iterator<Item = Channel> {
    (1..=CHANNELS).flat_map(|n| [Channel::In(n), Channel::Out(n)])
}

/// Returns every value of `param`'s range, one per step.
fn values(param: Param) -> impl Iterator<Item = f64> {
    let r = param.range();
    let scale = (1.0 / r.step).round();
    let (lo, hi) = ((r.min * scale).round() as i64, (r.max * scale).round() as i64);
    (lo..=hi).map(move |raw| raw as f64 / scale)
}

#[test]
fn every_value_on_one_address() {
    for param in Param::ALL {
        let ch = Channel::Out(1);
        for value in values(param) {
            let Ok(cmd) = Command::new(param, ch, 1, value) else {
                assert_eq!((param, value), (Param::EqType, 7.0), "only filter code 7 is not a value");
                continue;
            };
            let frame = cmd.encode(Seq::FIRST).unwrap();
            assert_eq!(Command::decode(&frame), Ok((cmd, Seq::FIRST)), "{cmd:?}");
        }
    }
}

#[test]
fn every_address_with_every_sequence_byte() {
    let mut seq = Seq::FIRST;
    for param in Param::ALL {
        for ch in channels() {
            for band in 0..=BANDS + 1 {
                let cmd = Command::new(param, ch, band, param.range().max).unwrap();
                match cmd.encode(seq) {
                    Ok(frame) => {
                        let (decoded, s) = Command::decode(&frame).unwrap();
                        assert_eq!(s, seq);
                        assert_eq!(*decoded.encode(s).unwrap(), *frame, "{cmd:?}");
                    }
                    Err(e) => assert!(matches!(e, Error::Band | Error::Absent | Error::Unknown), "{cmd:?}: {e:?}"),
                }
                seq = seq.next();
            }
        }
    }
}

#[test]
fn out_of_range_values_fail() {
    for param in Param::ALL {
        let r = param.range();
        for value in [r.min - r.step, r.max + r.step, f64::NAN, f64::INFINITY] {
            let built = Command::new(param, Channel::Out(1), 1, value).and_then(|c| c.encode(Seq::FIRST));
            assert_eq!(built, Err(Error::Value), "{param:?} {value}");
        }
    }
}
