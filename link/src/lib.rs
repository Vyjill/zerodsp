//! Blocking TCP connection to an ADMARK AD42 or AD442: sends one frame, then waits for the reply that carries
//! its sequence byte. The CLI and the GUI share it.
//!
//! The caller keeps the sequence counter and the policy: what to send, when to poll, when to reconnect.

use std::io::{self, Read, Write};
use std::net::{IpAddr, SocketAddr, TcpStream, ToSocketAddrs};
use std::time::{Duration, Instant};

use zerodsp::{Seq, reply_len, reply_seq};

/// TCP port of the unit's control protocol.
pub const PORT: u16 = 50675;
/// How long [`Link::connect`] tries each address, and how long a write may block.
pub const CONNECT_TIMEOUT: Duration = Duration::from_secs(2);

/// An open connection to a unit.
pub struct Link {
    stream: TcpStream,
    /// Bytes received but not yet cut into replies.
    pending: Vec<u8>,
    /// How long `exchange` waits for a reply.
    timeout: Duration,
}

/// What came back while waiting for the reply to one frame.
#[derive(Debug, Default)]
pub struct Answer {
    /// The reply that carries the frame's sequence byte, if it came in time.
    pub reply: Option<Vec<u8>>,
    /// Replies to other sequence bytes, such as late ones, in arrival order.
    pub stray: Vec<Vec<u8>>,
}

impl Link {
    /// Connects to `host`: an IP address, a name, or `host:port`. The port is 50675 unless `host` names one.
    /// `exchange` then waits up to `timeout` for each reply.
    ///
    /// Tries each address of `host` in turn. Returns the last error if none accepts.
    pub fn connect(host: &str, timeout: Duration) -> io::Result<Link> {
        let mut last = io::Error::new(io::ErrorKind::NotFound, "no address found");
        for addr in resolve(host)? {
            match TcpStream::connect_timeout(&addr, CONNECT_TIMEOUT) {
                Ok(stream) => {
                    stream.set_nodelay(true)?;
                    stream.set_write_timeout(Some(CONNECT_TIMEOUT))?;
                    return Ok(Link { stream, pending: Vec::new(), timeout });
                }
                Err(e) => last = e,
            }
        }
        Err(last)
    }

    /// Sends `frame`, whose sequence byte is `seq`, and waits for the reply that carries `seq`.
    ///
    /// Returns an error if the connection fails or closes, or if a reply is malformed:
    /// the stream can no longer be cut into replies.
    pub fn exchange(&mut self, frame: &[u8], seq: Seq) -> io::Result<Answer> {
        self.stream.write_all(frame)?;
        let deadline = Instant::now() + self.timeout;
        let mut answer = Answer::default();
        loop {
            while let Some(reply) = self.take_reply()? {
                if reply_seq(&reply) == Ok(seq) {
                    answer.reply = Some(reply);
                    return Ok(answer);
                }
                answer.stray.push(reply);
            }
            let left = deadline.saturating_duration_since(Instant::now());
            if left.is_zero() {
                return Ok(answer);
            }
            self.fill(left)?;
        }
    }

    /// Cuts the first reply off the pending bytes, once it is whole.
    fn take_reply(&mut self) -> io::Result<Option<Vec<u8>>> {
        match reply_len(&self.pending) {
            Some(len) if len <= self.pending.len() => {
                let reply: Vec<u8> = self.pending.drain(..len).collect();
                match reply_seq(&reply) {
                    Err(zerodsp::Error::Frame) => {
                        Err(io::Error::new(io::ErrorKind::InvalidData, format!("malformed reply: {}", spaced(&reply))))
                    }
                    _ => Ok(Some(reply)),
                }
            }
            _ => Ok(None),
        }
    }

    /// Appends what the unit sent within `wait` to the pending bytes. Returns an error if the connection
    /// failed or closed.
    fn fill(&mut self, wait: Duration) -> io::Result<()> {
        self.stream.set_read_timeout(Some(wait))?;
        let mut buf = [0; 4096];
        match self.stream.read(&mut buf) {
            Ok(0) => Err(io::Error::new(io::ErrorKind::UnexpectedEof, "the unit closed the connection")),
            Ok(n) => {
                self.pending.extend_from_slice(&buf[..n]);
                Ok(())
            }
            Err(e) if matches!(e.kind(), io::ErrorKind::WouldBlock | io::ErrorKind::TimedOut) => Ok(()),
            Err(e) if e.kind() == io::ErrorKind::Interrupted => Ok(()),
            Err(e) => Err(e),
        }
    }
}

/// Returns the socket addresses of `host`. A bare IP address or name gets port 50675.
///
/// Returns an error if `host` does not resolve, or resolves to no address.
pub fn resolve(host: &str) -> io::Result<Vec<SocketAddr>> {
    if let Ok(ip) = host.parse::<IpAddr>() {
        return Ok(vec![SocketAddr::new(ip, PORT)]);
    }
    let addrs: Vec<_> =
        if host.contains(':') { host.to_socket_addrs()?.collect() } else { (host, PORT).to_socket_addrs()?.collect() };
    if addrs.is_empty() {
        return Err(io::Error::new(io::ErrorKind::NotFound, "no address found"));
    }
    Ok(addrs)
}

/// Returns `bytes` as spaced hex: `44 44 57 …`.
fn spaced(bytes: &[u8]) -> String {
    bytes.iter().map(|b| format!("{b:02x}")).collect::<Vec<_>>().join(" ")
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::net::TcpListener;
    use std::thread;

    const SEQ: u8 = 0x01;

    /// Returns a 41-byte reply to sequence byte `seq`, with the header of the most common captured reply.
    fn reply(seq: u8) -> Vec<u8> {
        let mut r = vec![0x44, 0x44, 0x57, 0x00, 0x00, 0x00, 0x00, seq, 0x00, 0x1f];
        r.resize(41, 0x5a);
        r
    }

    /// Starts a fake unit that reads one frame, writes each of `chunks` apart, then closes after `hold`.
    /// Returns the result of one exchange with it, which waits up to `timeout` for the reply.
    fn exchange_with(chunks: Vec<Vec<u8>>, hold: Duration, timeout: Duration) -> io::Result<Answer> {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let addr = listener.local_addr().unwrap().to_string();
        thread::spawn(move || {
            let (mut stream, _) = listener.accept().unwrap();
            let _ = stream.read(&mut [0; 64]);
            for chunk in chunks {
                stream.write_all(&chunk).unwrap();
                thread::sleep(Duration::from_millis(5));
            }
            thread::sleep(hold);
        });
        let seq = Seq::new(SEQ).unwrap();
        Link::connect(&addr, timeout)?.exchange(&zerodsp::poll(seq), seq)
    }

    #[test]
    fn the_matching_reply_ends_the_wait_and_earlier_replies_are_stray() {
        let r = reply(SEQ);
        let (head, tail) = r.split_at(7);
        let chunks = vec![reply(0x05), head.to_vec(), tail.to_vec()];
        let answer = exchange_with(chunks, Duration::from_secs(1), Duration::from_secs(1)).unwrap();
        assert_eq!(answer.reply, Some(reply(SEQ)));
        assert_eq!(answer.stray, [reply(0x05)]);
    }

    #[test]
    fn no_reply_in_time_is_not_an_error() {
        let answer = exchange_with(vec![], Duration::from_secs(1), Duration::from_millis(50)).unwrap();
        assert_eq!((answer.reply, answer.stray.len()), (None, 0));
    }

    #[test]
    fn a_malformed_reply_and_a_closed_connection_are_errors() {
        let mut bad = reply(SEQ);
        bad[0] = 0x58;
        let err = exchange_with(vec![bad], Duration::ZERO, Duration::from_secs(1)).unwrap_err();
        assert_eq!(err.kind(), io::ErrorKind::InvalidData);
        assert!(err.to_string().starts_with("malformed reply: 58 44 57 00"), "{err}");
        let err = exchange_with(vec![], Duration::ZERO, Duration::from_secs(1)).unwrap_err();
        assert_eq!(err.kind(), io::ErrorKind::UnexpectedEof);
    }

    #[test]
    fn resolve_adds_the_default_port() {
        let one = |host| resolve(host).unwrap()[0].to_string();
        assert_eq!(one("169.254.107.75"), "169.254.107.75:50675");
        assert_eq!(one("169.254.107.75:9"), "169.254.107.75:9");
        assert_eq!(one("::1"), "[::1]:50675");
        assert_eq!(one("[::1]:9"), "[::1]:9");
        assert!(resolve("no-such-host.invalid").is_err());
    }
}
