package com.example.probe;

import java.io.IOException;
import java.net.InetAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.util.concurrent.atomic.AtomicInteger;

/** Reads a request, counts it and closes the connection without an answer. */
public final class DroppingServer {
  private static final AtomicInteger READ = new AtomicInteger();
  private static ServerSocket server;

  private DroppingServer() {}

  public static synchronized int start() throws IOException {
    READ.set(0);
    if (server == null) {
      server = new ServerSocket(0, 50, InetAddress.getByName("localhost"));
      Thread thread = new Thread(DroppingServer::run, "dropping-server");
      thread.setDaemon(true);
      thread.start();
    }
    return server.getLocalPort();
  }

  public static int read() {
    return READ.get();
  }

  private static void run() {
    while (true) {
      try (Socket socket = server.accept()) {
        socket.setSoTimeout(2000);
        byte[] buffer = new byte[8192];
        StringBuilder text = new StringBuilder();
        while (text.indexOf("END-OF-BODY") < 0) {
          int count = socket.getInputStream().read(buffer);
          if (count < 0) break;
          text.append(new String(buffer, 0, count, "UTF-8"));
        }
        if (text.indexOf("END-OF-BODY") >= 0) READ.incrementAndGet();
      } catch (IOException e) {
        // the next connection is served
      }
    }
  }
}
