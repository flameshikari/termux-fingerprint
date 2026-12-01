#define _GNU_SOURCE
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <getopt.h>
#include <poll.h>
#include <signal.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/random.h>
#include <sys/socket.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

#ifndef FINGERPRINT_VERSION
#define FINGERPRINT_VERSION "development"
#endif
#ifndef FINGERPRINT_INSTALLER_URL
#define FINGERPRINT_INSTALLER_URL "https://tfp.hexed.pw/"
#endif
#ifndef FINGERPRINT_DEADLINE_MS
#define FINGERPRINT_DEADLINE_MS 35000
#endif
#define MAX_PAYLOAD 65536

static volatile sig_atomic_t interrupted;

static void on_signal(int signal_number) {
    (void) signal_number;
    interrupted = 1;
}

static int64_t now_ms(void) {
    struct timespec now;
    if (clock_gettime(CLOCK_MONOTONIC, &now) != 0) return -1;
    return (int64_t) now.tv_sec * 1000 + now.tv_nsec / 1000000;
}

static bool wait_readable(int fd, int64_t deadline) {
    while (!interrupted) {
        int64_t remaining = deadline - now_ms();
        if (remaining <= 0) return false;
        struct pollfd request = {.fd = fd, .events = POLLIN};
        int result = poll(&request, 1, (int) remaining);
        if (result > 0) return (request.revents & (POLLIN | POLLHUP)) != 0;
        if (result == 0 || errno != EINTR) return false;
    }
    return false;
}

static bool read_exact(int fd, void *buffer, size_t size, int64_t deadline) {
    unsigned char *next = buffer;
    while (size > 0 && wait_readable(fd, deadline)) {
        ssize_t count = read(fd, next, size);
        if (count > 0) {
            next += count;
            size -= (size_t) count;
        } else if (count == 0 || (errno != EINTR && errno != EAGAIN)) {
            return false;
        }
    }
    return size == 0;
}

static bool random_token(char token[33]) {
    unsigned char bytes[16];
    size_t offset = 0;
    while (offset < sizeof(bytes) && !interrupted) {
        ssize_t count = getrandom(bytes + offset, sizeof(bytes) - offset, 0);
        if (count > 0) offset += (size_t) count;
        else if (count == 0 || errno != EINTR) return false;
    }
    if (offset != sizeof(bytes)) return false;
    for (size_t i = 0; i < sizeof(bytes); i++) {
        snprintf(token + i * 2, 3, "%02x", bytes[i]);
    }
    return true;
}

static pid_t launch_app(unsigned short port, const char *token,
                        const char *title, const char *description, const char *subtitle, const char *cancel) {
    pid_t child = fork();
    if (child != 0) {
        if (child > 0) setpgid(child, child);
        return child;
    }
    setpgid(0, 0);
    // am must not inherit the listener, stdout or SSH's stdin.
    int null_fd = open("/dev/null", O_RDWR);
    if (null_fd < 0) _exit(127);
    for (int fd = 0; fd < 3; fd++) {
        if (dup2(null_fd, fd) < 0) _exit(127);
    }
    if (null_fd > 2) close(null_fd);
    char port_text[6];
    char user_text[16];
    snprintf(port_text, sizeof(port_text), "%u", port);
    snprintf(user_text, sizeof(user_text), "%lu", (unsigned long) getuid() / 100000);
    // Every value is a separate argument; prompt text is never shell code.
    execlp("am", "am", "start", "--user", user_text, "--activity-no-animation", "-n",
           "pw.hexed.fingerprint/.MainActivity", "--ei", "port", port_text,
           "--es", "token", token, "--es", "title", title,
           "--es", "description", description, "--es", "subtitle", subtitle,
           "--es", "cancel", cancel, (char *) NULL);
    _exit(127);
}

static void stop_launcher(pid_t child) {
    if (child <= 0) return;
    // A stalled am must not outlive this invocation. It normally exits at launch.
    kill(-child, SIGKILL);
    while (waitpid(child, NULL, 0) < 0 && errno == EINTR) {}
}

static int authenticate(const char *title, const char *description, const char *subtitle, const char *cancel, bool silent) {
    int result = 1;
    int connection = -1;
    pid_t child = -1;
    char *payload = NULL;
    char token[33];
    if (!random_token(token)) return 1;

    int listener = socket(AF_INET, SOCK_STREAM | SOCK_CLOEXEC | SOCK_NONBLOCK, 0);
    if (listener < 0) return 1;
    struct sockaddr_in address = {
        .sin_family = AF_INET,
        .sin_addr.s_addr = htonl(INADDR_LOOPBACK),
        .sin_port = 0,
    };
    socklen_t address_size = sizeof(address);
    if (bind(listener, (struct sockaddr *) &address, sizeof(address)) != 0 ||
        listen(listener, 4) != 0 ||
        getsockname(listener, (struct sockaddr *) &address, &address_size) != 0) goto cleanup;

    int64_t deadline = now_ms() + FINGERPRINT_DEADLINE_MS;
    child = launch_app(ntohs(address.sin_port), token, title, description, subtitle, cancel);
    if (child < 0) goto cleanup;

    // Check am's exit while waiting for the app. Keep one deadline for launch,
    // accept and the complete response, including peers that stop mid-message.
    while (!interrupted && now_ms() < deadline) {
        if (child > 0) {
            int status;
            pid_t exited = waitpid(child, &status, WNOHANG);
            if (exited == child) {
                child = -1;
                if (!WIFEXITED(status) || WEXITSTATUS(status) != 0) {
                    if (!silent) fputs("error: could not launch Termux Fingerprint\n", stderr);
                    goto cleanup;
                }
            } else if (exited < 0 && errno != EINTR) goto cleanup;
        }
        int64_t tick = child > 0 ? now_ms() + 50 : deadline;
        if (tick > deadline) tick = deadline;
        if (!wait_readable(listener, tick)) continue;
        connection = accept4(listener, NULL, NULL, SOCK_CLOEXEC | SOCK_NONBLOCK);
        if (connection >= 0) break;
        if (errno != EAGAIN && errno != EINTR) goto cleanup;
    }
    if (connection < 0 || interrupted) goto cleanup;

    // Wire format: TFP1, the 32-byte token, a status byte (0/1), a big-endian
    // uint32 payload size, then UTF-8 JSON. Status comes from the app's result,
    // so the CLI does not need its own JSON library or subprocess.
    unsigned char header[41];
    if (!read_exact(connection, header, sizeof(header), deadline)) goto cleanup;
    if (memcmp(header, "TFP1", 4) != 0 || memcmp(header + 4, token, 32) != 0 ||
        header[36] > 1) {
        if (!silent) fputs("error: incompatible response; update the app and helper together\n", stderr);
        goto cleanup;
    }
    uint32_t network_size;
    memcpy(&network_size, header + 37, sizeof(network_size));
    uint32_t size = ntohl(network_size);
    if (size == 0 || size > MAX_PAYLOAD) goto cleanup;
    payload = malloc(size);
    if (payload == NULL || !read_exact(connection, payload, size, deadline)) goto cleanup;
    unsigned char extra;
    if (!wait_readable(connection, deadline) || read(connection, &extra, 1) != 0) goto cleanup;
    if (interrupted) goto cleanup;
    if (!silent && (fwrite(payload, 1, size, stdout) != size || putchar('\n') == EOF || fflush(stdout) != 0)) goto cleanup;
    result = header[36];

cleanup:
    free(payload);
    if (connection >= 0) close(connection);
    close(listener);
    stop_launcher(child);
    return result;
}

int main(int argc, char **argv) {
    const char *title = "Authenticate", *cancel = "Cancel";
    const char *description = "", *subtitle = "";
    static const struct option options[] = {
        {"title", required_argument, NULL, 't'},
        {"subtitle", required_argument, NULL, 's'},
        {"description", required_argument, NULL, 'd'},
        {"cancel", required_argument, NULL, 'c'},
        {"silent", no_argument, NULL, 'S'},
        {"allow-ssh", no_argument, NULL, 'a'},
        {"help", no_argument, NULL, 'h'},
        {"update", no_argument, NULL, 'u'},
        {"version", no_argument, NULL, 'V'},
        {0, 0, 0, 0}
    };
    const char *name = strrchr(argv[0], '/');
    name = name ? name + 1 : argv[0];
    bool silent = false;
    bool allow_ssh = false;
    int mode = 0;
    bool prompt_options = false;
    opterr = 0;
    int option;
    while ((option = getopt_long(argc, argv, "+:SahuVt:s:d:c:", options, NULL)) != -1) {
        switch (option) {
            case 'h': case 'u': case 'V':
                if (mode && mode != option) {
                    fprintf(stderr, "%s: --help, --version and --update are mutually exclusive\n", name);
                    goto usage_error;
                }
                mode = option;
                continue;
            case 'S': silent = true; break;
            case 'a': allow_ssh = true; break;
            case 't': title = optarg; break;
            case 'd': description = optarg; break;
            case 's': subtitle = optarg; break;
            case 'c': cancel = optarg; break;
            case ':':
                fprintf(stderr, "%s: missing argument for %s\n", name, argv[optind - 1]);
                goto usage_error;
            default:
                fprintf(stderr, "%s: invalid option: %s\n", name, argv[optind - 1]);
                goto usage_error;
        }
        prompt_options = true;
    }
    if (optind < argc) {
        fprintf(stderr, "%s: unexpected argument: %s\n", name, argv[optind]);
        goto usage_error;
    }
    if (mode && prompt_options) {
        fprintf(stderr, "%s: authentication options cannot be combined with --help, --version or --update\n", name);
        goto usage_error;
    }
    if (mode == 'h') {
        printf("Usage: %s [OPTION]...\n"
               "       %s --help | --version | --update\n\n"
               "Request biometric authentication on this device and print the JSON result.\n\n"
               "  -t, --title TEXT        Set the prompt title\n"
               "  -s, --subtitle TEXT     Set the prompt subtitle\n"
               "  -d, --description TEXT  Set the prompt description\n"
               "  -c, --cancel TEXT       Set the cancel button label\n"
               "  -a, --allow-ssh         Allow this request from an SSH session\n"
               "  -S, --silent            Suppress output and return only the exit status\n\n"
               "  -u, --update            Run the helper installer\n"
               "  -V, --version           Print the helper version and exit\n"
               "  -h, --help              Show this help and exit\n", name, name);
        return 0;
    }
    if (mode == 'V') {
        puts(FINGERPRINT_VERSION);
        return 0;
    }
    if (mode == 'u') {
        execlp("bash", "bash", "-o", "pipefail", "-c",
               "curl -fsSL -- \"$1\" | sh", "tfp-update", FINGERPRINT_INSTALLER_URL, (char *) NULL);
        perror("error: could not start installer");
        return 1;
    }
    const char *ssh_client = getenv("SSH_CLIENT");
    const char *ssh_tty = getenv("SSH_TTY");
    if (!allow_ssh && ((ssh_client && *ssh_client) || (ssh_tty && *ssh_tty))) return 1;

    struct sigaction action = {.sa_handler = on_signal};
    sigemptyset(&action.sa_mask);
    sigaction(SIGHUP, &action, NULL);
    sigaction(SIGINT, &action, NULL);
    sigaction(SIGTERM, &action, NULL);
    signal(SIGPIPE, SIG_IGN);
    return authenticate(title, description, subtitle, cancel, silent);

usage_error:
    fprintf(stderr, "Try '%s --help' for more information.\n", name);
    return 1;
}
