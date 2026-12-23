// Кейс 2: минимальный Rust-клиент к бэкенду aidi-web (только std).
// Запуск: aidi-client [host:port] [path]
// По умолчанию: aidi.prokhorovnick.ru:80 /api/health
use std::env;
use std::io::{Read, Write};
use std::net::{TcpStream, ToSocketAddrs};
use std::time::Duration;

fn main() {
    let host = env::args().nth(1).unwrap_or_else(|| "aidi.prokhorovnick.ru:80".to_string());
    let path = env::args().nth(2).unwrap_or_else(|| "/api/health".to_string());
    let addr = match host.to_socket_addrs().ok().and_then(|mut it| it.next()) {
        Some(a) => a,
        None => {
            eprintln!("не удалось разрешить адрес {}", host);
            std::process::exit(1);
        }
    };
    let mut stream = match TcpStream::connect_timeout(&addr, Duration::from_secs(5)) {
        Ok(s) => s,
        Err(e) => {
            eprintln!("connect {}: {}", host, e);
            std::process::exit(1);
        }
    };
    let _ = stream.set_read_timeout(Some(Duration::from_secs(5)));
    let request = format!(
        "GET {} HTTP/1.1\r\nHost: {}\r\nConnection: close\r\nUser-Agent: aidi-client/0.1\r\n\r\n",
        path,
        host.split(':').next().unwrap_or("aidi.prokhorovnick.ru")
    );
    if let Err(e) = stream.write_all(request.as_bytes()) {
        eprintln!("write: {}", e);
        std::process::exit(1);
    }
    let mut response = String::new();
    if let Err(e) = stream.read_to_string(&mut response) {
        eprintln!("read: {}", e);
        std::process::exit(1);
    }
    println!("{}", response.trim_end());
}
