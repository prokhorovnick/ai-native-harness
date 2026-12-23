// Кейс 9: рефакторинг aidi-health на C++17 (без внешних библиотек).
// GET /health -> {"status":"ok","service":"aidi-health-cpp","host":"...","time":"..."}
#include <arpa/inet.h>
#include <ctime>
#include <cstring>
#include <iostream>
#include <netinet/in.h>
#include <sstream>
#include <string>
#include <sys/socket.h>
#include <unistd.h>

static std::string now_utc() {
    std::time_t t = std::time(nullptr);
    std::tm tm{};
    gmtime_r(&t, &tm);
    char buf[32];
    std::strftime(buf, sizeof(buf), "%Y-%m-%dT%H:%M:%SZ", &tm);
    return buf;
}

int main() {
    const int port = 8003;
    int server = socket(AF_INET, SOCK_STREAM, 0);
    if (server < 0) { std::perror("socket"); return 1; }
    int one = 1;
    setsockopt(server, SOL_SOCKET, SO_REUSEADDR, &one, sizeof(one));
    sockaddr_in addr{};
    addr.sin_family = AF_INET;
    addr.sin_port = htons(port);
    addr.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    if (bind(server, reinterpret_cast<sockaddr*>(&addr), sizeof(addr)) < 0) { std::perror("bind"); return 1; }
    if (listen(server, 32) < 0) { std::perror("listen"); return 1; }
    char host[256] = "aidi-ss-01";
    gethostname(host, sizeof(host) - 1);
    while (true) {
        int client = accept(server, nullptr, nullptr);
        if (client < 0) continue;
        char req[2048];
        ssize_t n = read(client, req, sizeof(req) - 1);
        std::string path = "/";
        if (n > 0) {
            req[n] = '\0';
            std::istringstream line{std::string(req)};
            std::string method;
            line >> method >> path;
        }
        std::string body;
        int status = 200;
        std::string reason = "OK";
        if (path == "/health" || path == "/api/health") {
            body = std::string("{\"status\":\"ok\",\"service\":\"aidi-health-cpp\",\"host\":\"") + host +
                   "\",\"time\":\"" + now_utc() + "\"}";
        } else {
            status = 404; reason = "Not Found"; body = "{\"error\":\"not found\"}";
        }
        std::ostringstream resp;
        resp << "HTTP/1.1 " << status << " " << reason << "\r\n"
             << "Content-Type: application/json; charset=utf-8\r\n"
             << "Content-Length: " << body.size() << "\r\n"
             << "Connection: close\r\n\r\n" << body;
        std::string out = resp.str();
        (void)write(client, out.data(), out.size());
        close(client);
    }
}
