//! `admark`: sends control frames to an ADMARK AD42 or AD442 unit. See README.md.

mod args;
mod help;
mod link;
mod sim;
mod unit;

use std::fmt;
use std::io;
use std::iter;
use std::path::{Path, PathBuf};
use std::process::ExitCode;
use std::thread;
use std::time::{Duration, Instant};

use admark::{Command, Frame, Seq};
use clap::{Parser, Subcommand};

use args::{Allow, spaced};
use link::{Answer, Link, PORT};
use unit::Model;

#[derive(Parser)]
#[command(
    version,
    about = "Sends control frames to an ADMARK AD42 or AD442 unit",
    styles = help::STYLES,
    after_help = help::main(),
    arg_required_else_help = true
)]
struct Cli {
    /// Unit as host or host:port; port 50675 by default
    #[arg(short = 'H', long, env = "ADMARK_HOST", global = true)]
    host: Option<String>,
    /// Print the frames instead of sending them. Needs no host
    #[arg(short = 'n', long, global = true)]
    dry_run: bool,
    /// Print each frame (>) and each reply (<) on stderr, in hex
    #[arg(short, long, global = true)]
    verbose: bool,
    /// How long to wait for each reply, in ms
    #[arg(short, long, value_name = "MS", default_value_t = 500, global = true)]
    timeout: u64,
    #[command(subcommand)]
    command: Cmd,
}

#[derive(Subcommand)]
enum Cmd {
    /// Set controls: TARGET… FIELD=VALUE…, such as out1.eq1 type=bell freq=440
    #[command(override_usage = help::set_usage(), after_help = help::set(), arg_required_else_help = true)]
    Set {
        /// A target, or a FIELD=VALUE field. Targets first; all are listed below
        #[arg(value_name = "WORD", required_unless_present = "file")]
        words: Vec<String>,
        /// Read one "TARGET… FIELD=VALUE…" command per line; - reads stdin
        #[arg(short, long, conflicts_with = "words")]
        file: Option<PathBuf>,
        /// Allow addresses never seen in a capture
        #[arg(long)]
        unverified: bool,
        /// Allow mute=off on an output, and an output gain above 0 dB
        #[arg(long)]
        force: bool,
    },
    /// Print frames as the set words that rebuild them
    #[command(after_help = help::decode())]
    Decode {
        /// Frames in hex, joined into one stream. Without any, reads stdin
        hex: Vec<String>,
    },
    /// Send polls and report each reply
    #[command(after_help = help::poll())]
    Poll {
        /// Polls to send; 0 sends until Ctrl-C
        #[arg(short, long, value_name = "N", default_value_t = 1)]
        count: usize,
        /// Time between the starts of two polls, in ms
        #[arg(short, long, value_name = "MS", default_value_t = 60)]
        interval: u64,
    },
    /// Simulate a unit: print, apply and answer the frames that clients send
    #[command(after_help = help::sim())]
    Sim {
        /// Address and port to listen on
        #[arg(short, long, value_name = "ADDR", default_value_t = format!("127.0.0.1:{PORT}"))]
        listen: String,
        /// Unit to simulate
        #[arg(short, long, value_enum, default_value_t = Model::Ad42)]
        model: Model,
    },
}

/// Why a run failed. Each variant is one exit code: see README.md, "What the exit code means".
#[derive(Debug)]
enum Failure {
    /// Bad arguments, values or frames. `set` sent nothing.
    Usage(String),
    /// The connection failed, closed, or carried a malformed reply.
    Link(String),
    /// Frames were sent, and `missing` of the `sent` got no reply.
    NoReply { missing: usize, sent: usize },
}

impl Failure {
    const fn code(&self) -> u8 {
        match self {
            Failure::Usage(_) => 1,
            Failure::Link(_) => 2,
            Failure::NoReply { .. } => 3,
        }
    }
}

impl fmt::Display for Failure {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Failure::Usage(why) | Failure::Link(why) => f.write_str(why),
            Failure::NoReply { missing, sent } => write!(f, "{missing} of {sent} frames got no reply"),
        }
    }
}

fn main() -> ExitCode {
    let cli = match Cli::try_parse() {
        Ok(cli) => cli,
        Err(e) => {
            let _ = e.print();
            // clap's usage errors exit with 2, which means a connection failure here.
            return ExitCode::from(if e.use_stderr() { 1 } else { 0 });
        }
    };
    match run(&cli) {
        Ok(()) => ExitCode::SUCCESS,
        Err(failure) => {
            eprintln!("admark: {failure}");
            ExitCode::from(failure.code())
        }
    }
}

fn run(cli: &Cli) -> Result<(), Failure> {
    match &cli.command {
        Cmd::Set { words, file, unverified, force } => {
            let allow = Allow { unverified: *unverified, force: *force };
            let cmds = match file {
                Some(path) => read_file(path, allow)?,
                None => args::parse(words, allow).map_err(Failure::Usage)?,
            };
            set(cli, &cmds)
        }
        Cmd::Decode { hex } => decode(hex),
        Cmd::Poll { count, interval } => poll(cli, *count, Duration::from_millis(*interval)),
        Cmd::Sim { listen, model } => {
            sim::serve(listen, *model, cli.verbose).map_err(|e| Failure::Link(format!("{listen}: {e}")))
        }
    }
}

/// Parses the commands of file `path`, or of stdin if `path` is `-`. Fails if it holds none.
fn read_file(path: &Path, allow: Allow) -> Result<Vec<Command>, Failure> {
    let name = path.display();
    let text = if path == Path::new("-") { io::read_to_string(io::stdin()) } else { std::fs::read_to_string(path) }
        .map_err(|e| Failure::Usage(format!("{name}: {e}")))?;
    match args::parse_lines(&text, allow) {
        Ok(cmds) if cmds.is_empty() => Err(Failure::Usage(format!("{name}: no command"))),
        Ok(cmds) => Ok(cmds),
        Err(e) => Err(Failure::Usage(format!("{name}:{e}"))),
    }
}

/// Sends `cmds`, one frame each, on one connection. With `-n`, prints the frames instead.
fn set(cli: &Cli, cmds: &[Command]) -> Result<(), Failure> {
    let frames = seqs()
        .zip(cmds)
        .map(|(seq, cmd)| cmd.encode(seq).map(|frame| (seq, frame, args::label(&frame, cmd))))
        .collect::<Result<Vec<(Seq, Frame, String)>, _>>()
        .map_err(|e| Failure::Usage(e.to_string()))?;
    let width = frames.iter().map(|(_, f, _)| 3 * f.len() - 1).max().unwrap_or(0);
    let line = |frame: &Frame, label: &str| format!("{:width$}   {label}", frame.to_string());
    if cli.dry_run {
        frames.iter().for_each(|(_, frame, label)| println!("{}", line(frame, label)));
        return Ok(());
    }
    let mut link = connect(cli)?;
    let mut missing = 0;
    for (seq, frame, label) in &frames {
        if exchange(&mut link, frame, *seq, &line(frame, label), cli.verbose)?.reply.is_none() {
            eprintln!("admark: {label}: no reply within {} ms", cli.timeout);
            missing += 1;
        }
    }
    match missing {
        0 => Ok(()),
        _ => Err(Failure::NoReply { missing, sent: frames.len() }),
    }
}

/// Prints the frames in `hex` as `set` text; reads stdin, one stream per line, if `hex` is empty.
/// Reports each frame it cannot read and goes on.
fn decode(hex: &[String]) -> Result<(), Failure> {
    let streams: Box<dyn Iterator<Item = io::Result<String>>> = match hex {
        [] => Box::new(io::stdin().lines()),
        _ => Box::new(iter::once(Ok(hex.concat()))),
    };
    let mut failed = 0;
    for text in streams {
        let text = text.map_err(|e| Failure::Usage(format!("stdin: {e}")))?;
        let text = text.trim();
        if text.is_empty() || text.starts_with('#') {
            continue;
        }
        let Some(bytes) = args::hex(text) else {
            eprintln!("admark: {text}: not hex");
            failed += 1;
            continue;
        };
        for (frame, read) in args::decode(&bytes) {
            match read {
                Ok(words) => println!("{words}"),
                Err(why) => {
                    eprintln!("admark: {}: {why}", spaced(frame));
                    failed += 1;
                }
            }
        }
    }
    match failed {
        0 => Ok(()),
        _ => Err(Failure::Usage(format!("{failed} frame{} not read", if failed == 1 { "" } else { "s" }))),
    }
}

/// Sends `count` polls, or polls until interrupted if `count` is 0, one every `interval`. Prints one line each.
fn poll(cli: &Cli, count: usize, interval: Duration) -> Result<(), Failure> {
    let mut link = if cli.dry_run { None } else { Some(connect(cli)?) };
    let (mut sent, mut missing) = (0, 0);
    let mut next = Instant::now();
    for seq in seqs().take(if count == 0 { usize::MAX } else { count }) {
        thread::sleep(next.saturating_duration_since(Instant::now()));
        next += interval;
        let frame = admark::poll(seq);
        let Some(link) = link.as_mut() else {
            println!("{frame}");
            continue;
        };
        let start = Instant::now();
        let reply = exchange(link, &frame, seq, &frame.to_string(), cli.verbose)?.reply;
        let ms = start.elapsed().as_secs_f64() * 1000.0;
        match reply {
            Some(r) => println!("{:02x}  {} bytes  {ms:.1} ms", seq.get(), r.len()),
            None => {
                println!("{:02x}  no reply", seq.get());
                missing += 1;
            }
        }
        sent += 1;
    }
    match missing {
        0 => Ok(()),
        _ => Err(Failure::NoReply { missing, sent }),
    }
}

fn connect(cli: &Cli) -> Result<Link, Failure> {
    let host =
        cli.host.as_deref().ok_or_else(|| Failure::Usage("no unit address: pass -H or set ADMARK_HOST".into()))?;
    Link::connect(host, Duration::from_millis(cli.timeout)).map_err(|e| Failure::Link(format!("{host}: {e}")))
}

/// Sends `frame` with sequence byte `seq`. If `verbose`, prints `shown` and every reply on stderr.
fn exchange(link: &mut Link, frame: &[u8], seq: Seq, shown: &str, verbose: bool) -> Result<Answer, Failure> {
    if verbose {
        eprintln!("> {shown}");
    }
    let answer = link.exchange(frame, seq).map_err(|e| Failure::Link(e.to_string()))?;
    if verbose {
        answer.stray.iter().for_each(|r| eprintln!("< {}   (stray)", spaced(r)));
        answer.reply.iter().for_each(|r| eprintln!("< {}", spaced(r)));
    }
    Ok(answer)
}

/// Returns the sequence bytes of one connection, in order, from `Seq::FIRST`.
fn seqs() -> impl Iterator<Item = Seq> {
    iter::successors(Some(Seq::FIRST), |s| Some(s.next()))
}
