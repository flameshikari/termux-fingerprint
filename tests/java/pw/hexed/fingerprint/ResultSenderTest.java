package pw.hexed.fingerprint;

import java.net.ServerSocket;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Arrays;
import java.util.List;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicReference;

// Standalone socket tests; compile alongside ResultSender.java and run this main.
public final class ResultSenderTest {
    private static void check(boolean condition, String message) {
        if (!condition) throw new AssertionError(message);
    }

    public static void main(String[] args) throws Exception {
        String payload = "{\"auth_result\":\"AUTH_RESULT_SUCCESS\",\"text\":\"Отпечаток\"}";
        AtomicReference<Boolean> delivered = new AtomicReference<>();
        try (ServerSocket server = new ServerSocket(0)) {
            server.setSoTimeout(5000);
            Thread sender = new Thread(() -> delivered.set(ResultSender.send(payload, server.getLocalPort())));
            sender.start();
            try (var socket = server.accept()) {
                socket.setSoTimeout(5000);
                check(new String(socket.getInputStream().readAllBytes(), StandardCharsets.UTF_8)
                        .equals(payload + "\n"), "payload changed");
            }
            sender.join(5000);
            check(!sender.isAlive(), "sender stuck");
            check(Boolean.TRUE.equals(delivered.get()), "send failed");
        }

        int port;
        try (ServerSocket reservation = new ServerSocket(0)) { port = reservation.getLocalPort(); }
        delivered.set(null);
        Thread delayed = new Thread(() -> delivered.set(ResultSender.send(payload, port)));
        delayed.start();
        Thread.sleep(350);
        try (ServerSocket server = new ServerSocket(port)) {
            server.setSoTimeout(5000);
            try (var socket = server.accept()) {
                socket.setSoTimeout(5000);
                check(socket.getInputStream().readAllBytes().length > 0, "empty retry payload");
            }
        }
        delayed.join(5000);
        check(Boolean.TRUE.equals(delivered.get()), "listener startup retry failed");

        long started = System.nanoTime();
        check(!ResultSender.send(payload, port), "unreachable listener succeeded");
        long elapsed = (System.nanoTime() - started) / 1_000_000;
        check(elapsed >= 2500 && elapsed < 5000, "retry budget: " + elapsed);

        AtomicBoolean interruptPreserved = new AtomicBoolean();
        delivered.set(null);
        Thread interrupted = new Thread(() -> {
            delivered.set(ResultSender.send(payload, port));
            interruptPreserved.set(Thread.currentThread().isInterrupted());
        });
        interrupted.start();
        Thread.sleep(150);
        interrupted.interrupt();
        interrupted.join(1000);
        check(!interrupted.isAlive() && Boolean.FALSE.equals(delivered.get()), "interrupt ignored");
        check(interruptPreserved.get(), "interrupt flag lost");
        check(!ResultSender.send(payload, -1) && !ResultSender.send(payload, 65536), "invalid port accepted");
        check(!ResultSender.send(payload, port, "invalid", true), "invalid token accepted");
        if (args.length == 1) testNativeHelper(args[0]);
        System.out.println("ResultSender socket tests passed");
    }

    private static String shellQuote(String value) {
        return "'" + value.replace("'", "'\\''") + "'";
    }

    private static void testNativeHelper(String executable) throws Exception {
        Path directory = Files.createTempDirectory("fingerprint-peer-");
        Path am = directory.resolve("am");
        try {
            // Exercise the production C receiver against the production Java
            // sender; only Android's activity launch is replaced for the host.
            Files.writeString(am, "#!/bin/sh\nexec " +
                shellQuote(Path.of(System.getProperty("java.home"), "bin", "java").toString()) +
                " -cp " + shellQuote(System.getProperty("java.class.path")) + " " +
                shellQuote(App.class.getName()) + " \"$@\"\n");
            check(am.toFile().setExecutable(true), "cannot prepare mock am");
            for (boolean success : new boolean[] {true, false}) {
                String payload = "{\"auth_result\":\"AUTH_RESULT_" + (success ? "SUCCESS" : "FAILURE") + "\"}";
                ProcessBuilder builder = new ProcessBuilder(executable);
                builder.environment().put("PATH", directory + ":" + System.getenv("PATH"));
                builder.environment().put("TEST_RESPONSE", payload);
                builder.environment().put("TEST_SUCCESS", Boolean.toString(success));
                builder.environment().remove("SSH_CLIENT");
                builder.environment().remove("SSH_TTY");
                Process process = builder.start();
                try {
                    check(process.waitFor(5, TimeUnit.SECONDS), "native exchange timed out");
                    check(process.exitValue() == (success ? 0 : 1), "native exit status mismatch");
                    check(new String(process.getInputStream().readAllBytes(), StandardCharsets.UTF_8)
                        .equals(payload + "\n"), "native stdout mismatch");
                } finally {
                    if (process.isAlive()) process.destroyForcibly().waitFor();
                }
            }
            System.out.println("Java to native CLI exchange passed");
        } finally {
            Files.deleteIfExists(am);
            Files.deleteIfExists(directory);
        }
    }

    public static final class App {
        public static void main(String[] args) {
            List<String> values = Arrays.asList(args);
            int port = Integer.parseInt(values.get(values.indexOf("port") + 1));
            String token = values.get(values.indexOf("token") + 1);
            boolean sent = ResultSender.send(System.getenv("TEST_RESPONSE"), port, token,
                Boolean.parseBoolean(System.getenv("TEST_SUCCESS")));
            System.exit(sent ? 0 : 1);
        }
    }
}
