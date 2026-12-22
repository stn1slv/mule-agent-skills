package com.example.probe;

import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.util.Collections;
import java.util.List;
import java.util.concurrent.CopyOnWriteArrayList;
import org.apache.sshd.common.file.virtualfs.VirtualFileSystemFactory;
import org.apache.sshd.server.SshServer;
import org.apache.sshd.server.keyprovider.SimpleGeneratorHostKeyProvider;
import org.apache.sshd.sftp.server.SftpSubsystemFactory;

/** A local SFTP server for the probe, and a list where listener flows record what they read. */
public class SftpServer {
  private static SshServer server;
  private static Path root;
  private static final List<String> seen = new CopyOnWriteArrayList<>();

  public static synchronized String start(String folder, String port) throws Exception {
    if (server != null) return "already";
    root = Paths.get(folder);
    if (Files.exists(root)) {  // start every run with an empty folder
      try (java.util.stream.Stream<Path> walk = Files.walk(root)) {
        walk.sorted(java.util.Comparator.reverseOrder()).forEach(p -> p.toFile().delete());
      }
    }
    Files.createDirectories(root);
    seen.clear();
    SshServer s = SshServer.setUpDefaultServer();
    s.setHost("127.0.0.1");
    s.setPort(Integer.parseInt(port));
    s.setKeyPairProvider(new SimpleGeneratorHostKeyProvider(root.getParent().resolve("hostkey.ser")));
    s.setPasswordAuthenticator((u, p, session) -> "probe".equals(u) && "probe".equals(p));
    s.setSubsystemFactories(Collections.singletonList(new SftpSubsystemFactory()));
    s.setFileSystemFactory(new VirtualFileSystemFactory(root));
    s.start();
    server = s;
    return "started";
  }

  public static synchronized String stop() throws Exception {
    if (server != null) { server.stop(true); server = null; }
    return "stopped";
  }

  /** Write a file on the server side, outside the connector. */
  public static String put(String path, String content) throws Exception {
    Path p = root.resolve(path);
    Files.createDirectories(p.getParent());
    Files.write(p, content.getBytes("UTF-8"));
    return path;
  }

  public static String mkdir(String path) throws Exception { Files.createDirectories(root.resolve(path)); return path; }

  /** Creates a file whose modified time is one hour back. */
  public static String putOld(String path, String content) throws Exception {
    Path temp = Files.createTempFile("probe", ".tmp");
    Files.write(temp, content.getBytes("UTF-8"));
    Files.setLastModifiedTime(temp, java.nio.file.attribute.FileTime.fromMillis(System.currentTimeMillis() - 3600000L));
    Path target = root.resolve(path);
    Files.createDirectories(target.getParent());
    Files.move(temp, target);
    return path;
  }

  public static int countPrefix(String prefix) { int n = 0; for (String s : seen) if (s.startsWith(prefix)) n++; return n; }

  public static boolean exists(String path) { return Files.exists(root.resolve(path)); }

  public static String record(String what) { seen.add(what); return what; }

  public static int count(String what) { int n = 0; for (String s : seen) if (s.equals(what)) n++; return n; }

  public static List<String> seen() { return seen; }

  /** Wait up to timeoutMs until each listener has done what the test checks; true when all did in time. */
  public static boolean waitForListeners(String timeoutMs) throws InterruptedException {
    long end = System.currentTimeMillis() + Long.parseLong(timeoutMs);
    while (System.currentTimeMillis() < end) {
      if (count("/l1/f.txt") >= 2 && count("/l2/done/f.txt") >= 2 && count("/l3/f.txt") >= 1
          && !exists("l3/f.txt") && count("/l4/f.txt") >= 2) {
        return true;
      }
      Thread.sleep(50);
    }
    return false;
  }
}
