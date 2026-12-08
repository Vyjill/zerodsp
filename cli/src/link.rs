//! TCP link to a unit: sends one frame at a time, then waits for the reply that carries its sequence byte.
//! See README.md, "How it talks to the unit".

use std::io::{self, Read, Write};
use std::net::{IpAddr, SocketAddr, TcpStream, ToSocketAddrs};
use std::time::{Duration, Instant};

use admark::{Seq, reply_len, reply_seq};

use crate::args::spaced;

/// TCP port of the unit's control protocol.
pub const PORT: u16 = 50675;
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
                    Err(admark::Error::Frame) => {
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
fn resolve(host: &str) -> io::Result<Vec<SocketAddr>> {
    if let Ok(ip) = host.parse::<IpAddr>() {
        return Ok(vec![SocketAddr::new(ip, PORT)]);
    }
    let addrs = if host.contains(':') { host.to_socket_addrs()? } else { (host, PORT).to_socket_addrs()? };
    Ok(addrs.collect())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn resolve_adds_the_default_port() {
        let one = |host| resolve(host).unwrap()[0].to_string();
        assert_eq!(one("169.254.107.75"), "169.254.107.75:50675");
        assert_eq!(one("169.254.107.75:9"), "169.254.107.75:9");
        assert_eq!(one("::1"), "[::1]:50675");
        assert_eq!(one("[::1]:9"), "[::1]:9");
    }
}
