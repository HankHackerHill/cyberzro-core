/* Diskless fixture only: serve the fixed test message echo on the isolated link. */
#include <arpa/inet.h>
#include <signal.h>
#include <sys/socket.h>
#include <unistd.h>

int main(void) {
    int listener = socket(AF_INET, SOCK_STREAM, 0);
    struct sockaddr_in address = {.sin_family = AF_INET, .sin_port = htons(19004)};
    signal(SIGPIPE, SIG_IGN);
    if (listener < 0 || inet_pton(AF_INET, "192.0.2.2", &address.sin_addr) != 1 ||
        bind(listener, (struct sockaddr *)&address, sizeof(address)) || listen(listener, 1))
        return 1;
    for (;;) {
        int client = accept(listener, 0, 0);
        if (client < 0) return 1;
        char data[64];
        ssize_t size;
        while ((size = read(client, data, sizeof(data))) > 0) {
            ssize_t pos = 0;
            while (pos < size) {
                ssize_t sent = write(client, data + pos, (size_t)(size - pos));
                if (sent <= 0) break;
                pos += sent;
            }
            if (pos < size) break;
        }
        close(client);
    }
}
