package pw.hexed.fingerprint;

import java.io.IOException;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.TimeUnit;

final class ResultSender {
    private static final int DELIVERY_TIMEOUT_MS = 3000;
    private static final int CONNECT_TIMEOUT_MS = 250;
    private static final int RETRY_DELAY_MS = 100;

    private ResultSender() {}

    static boolean send(String result, int port) {
        return send(result, port, null, false);
    }

    static boolean send(String result, int port, String token, boolean success) {
        if (port <= 0 || port > 65535) return false;
        if (token != null && !token.matches("[0-9a-f]{32}")) return false;

        byte[] payload = (result + "\n").getBytes(StandardCharsets.UTF_8);
        if (token != null) {
            // Big-endian framing lets the native helper validate a whole reply
            // and return its status without parsing JSON. Legacy helpers keep
            // receiving plain JSON when no token extra was supplied.
            byte[] json = result.getBytes(StandardCharsets.UTF_8);
            if (json.length == 0 || json.length > 65536) return false;
            payload = ByteBuffer.allocate(41 + json.length)
                .put("TFP1".getBytes(StandardCharsets.US_ASCII))
                .put(token.getBytes(StandardCharsets.US_ASCII))
                .put((byte) (success ? 0 : 1)).putInt(json.length).put(json).array();
        }
        InetSocketAddress address = new InetSocketAddress("127.0.0.1", port);
        long deadline = System.nanoTime() + TimeUnit.MILLISECONDS.toNanos(DELIVERY_TIMEOUT_MS);

        while (!Thread.currentThread().isInterrupted()) {
            long remaining = TimeUnit.NANOSECONDS.toMillis(deadline - System.nanoTime());
            if (remaining <= 0) return false;

            try (Socket socket = new Socket()) {
                socket.connect(address, (int) Math.min(CONNECT_TIMEOUT_MS, remaining));
                socket.getOutputStream().write(payload);
                return true;
            } catch (IOException e) {
                remaining = TimeUnit.NANOSECONDS.toMillis(deadline - System.nanoTime());
                if (remaining <= 0) return false;
                try {
                    Thread.sleep(Math.min(RETRY_DELAY_MS, remaining));
                } catch (InterruptedException interrupted) {
                    Thread.currentThread().interrupt();
                    return false;
                }
            }
        }
        return false;
    }
}
