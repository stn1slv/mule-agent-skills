package com.example.probe;

import com.icegreen.greenmail.store.MailFolder;
import com.icegreen.greenmail.store.StoredMessage;
import com.icegreen.greenmail.user.GreenMailUser;
import com.icegreen.greenmail.util.GreenMail;
import com.icegreen.greenmail.util.GreenMailUtil;
import com.icegreen.greenmail.util.ServerSetup;
import jakarta.mail.internet.MimeMessage;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.CopyOnWriteArrayList;

/** A local mail server for the probe, a sender and a reader outside Mule, and a list of what the flows saw. */
public class Mail {
  private static GreenMail g;
  private static GreenMailUser user;
  private static final List<String> seen = new CopyOnWriteArrayList<>();

  public static synchronized String start(String smtp, String imap) {
    if (g != null) return "already";
    g = new GreenMail(new ServerSetup[] {new ServerSetup(Integer.parseInt(smtp), "127.0.0.1", "smtp"),
        new ServerSetup(Integer.parseInt(imap), "127.0.0.1", "imap")});
    g.start();
    user = g.setUser("orders@example.com", "orders", "secret-pw");
    return "started";
  }

  /** Puts a mail into a folder as another system would; lines end with | in the text. */
  public static String put(String folder, String mail) throws Exception {
    var hosts = g.getManagers().getImapHostManager();
    MailFolder f = "INBOX".equals(folder) ? hosts.getInbox(user) : hosts.getFolder(user, folder);
    if (f == null) f = hosts.createMailbox(user, folder);
    if (!mail.isEmpty()) f.store(GreenMailUtil.newMimeMessage(mail.replace("|", "\r\n")));
    return folder;
  }

  /** The same, but somebody has opened the mail already. */
  public static String putRead(String folder, String mail) throws Exception {
    put(folder, mail);
    MailFolder f = g.getManagers().getImapHostManager().getFolder(user, folder);
    for (StoredMessage m : f.getMessages()) m.setFlag(jakarta.mail.Flags.Flag.SEEN, true);
    return folder;
  }

  /** The subjects and flags in a folder. */
  public static String look(String folder) throws Exception {
    MailFolder f = g.getManagers().getImapHostManager().getFolder(user, folder);
    if (f == null) return "no folder";
    List<String> out = new ArrayList<>();
    for (StoredMessage m : f.getMessages()) {
      out.add(m.getMimeMessage().getSubject() + (m.isSet(jakarta.mail.Flags.Flag.SEEN) ? " seen" : "")
          + (m.isSet(jakarta.mail.Flags.Flag.DELETED) ? " deleted" : ""));
    }
    return out.toString();
  }

  /** The last mail that arrived by SMTP with this word in its subject, as text. */
  public static String got(String word) throws Exception {
    MimeMessage[] all = g.getReceivedMessages();
    for (int i = all.length - 1; i >= 0; i--) {
      if (String.valueOf(all[i].getSubject()).contains(word)) return GreenMailUtil.getWholeMessage(all[i]);
    }
    return "none";
  }

  /** Stops the server and starts it again on the same ports, with an empty mailbox. */
  public static synchronized String restart(String smtp, String imap) {
    g.stop();
    g = null;
    return start(smtp, imap);
  }

  public static String saw(String what) { seen.add(what); return what; }

  public static int count(String what) { return (int) seen.stream().filter(what::equals).count(); }

  public static String sleep(int millis) throws Exception { Thread.sleep(millis); return ""; }
}
