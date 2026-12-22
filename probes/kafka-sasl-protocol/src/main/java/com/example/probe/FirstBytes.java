package com.example.probe;

import java.io.IOException;
import java.net.InetAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;

/** Accepts connections and says whether the client starts with TLS. It never answers, so no broker is needed. */
public final class FirstBytes {
  private static final Map<String, String> FIRST = new ConcurrentHashMap<>();

  private FirstBytes() {}

  /** Listens on the port and remembers the first bytes under the name. */
  public static String listen(String name, String port) throws IOException {
    ServerSocket server = new ServerSocket(Integer.parseInt(port), 50, InetAddress.getByName("127.0.0.1"));
    Thread thread = new Thread(() -> run(name, server), "first-bytes-" + name);
    thread.setDaemon(true);
    thread.start();
    return name;
  }

  private static void run(String name, ServerSocket server) {
    while (true) {
      try (Socket socket = server.accept()) {
        socket.setSoTimeout(3000);
        byte[] start = socket.getInputStream().readNBytes(6);
        // A TLS record starts with 0x16 0x03; a Kafka request with its length (4 bytes) and the API key.
        boolean tls = start.length > 1 && start[0] == 0x16 && start[1] == 0x03;
        if (start.length == 6) FIRST.putIfAbsent(name, tls ? "TLS" : start[0] == 0 && start[1] == 0 ? "plain Kafka request, API key " + start[5] : "other");
      } catch (IOException e) {
        // the next connection is served
      }
    }
  }

  public static String first(String name) throws InterruptedException {
    long end = System.currentTimeMillis() + 15_000;
    while (!FIRST.containsKey(name) && System.currentTimeMillis() < end) {
      Thread.sleep(50);
    }
    return FIRST.getOrDefault(name, "nothing");
  }
}
