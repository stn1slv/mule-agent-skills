package com.example.probe;

import java.util.List;
import java.util.concurrent.CopyOnWriteArrayList;
import javax.jms.BytesMessage;
import javax.jms.Connection;
import javax.jms.Message;
import javax.jms.MessageConsumer;
import javax.jms.Session;
import org.apache.activemq.ActiveMQConnectionFactory;
import org.apache.activemq.broker.BrokerService;

/** A local ActiveMQ broker for the probe, a producer and a consumer outside Mule, and a list of what the flows saw. */
public class Broker {
  private static BrokerService broker;
  private static String url;
  private static final List<String> seen = new CopyOnWriteArrayList<>();

  public static synchronized String start(String port) throws Exception {
    if (broker != null) return "already";
    url = "tcp://127.0.0.1:" + port;
    BrokerService b = new BrokerService();
    b.setPersistent(false);
    b.setUseJmx(false);
    b.setBrokerName("probe");
    b.addConnector(url);
    b.start();
    b.waitUntilStarted();
    broker = b;
    return "started";
  }

  /** A message of another system: text or bytes, without the properties that the Mule connector adds. */
  public static String send(String queue, String text, boolean bytes) throws Exception {
    Connection c = new ActiveMQConnectionFactory(url).createConnection();
    try {
      Session s = c.createSession(false, Session.AUTO_ACKNOWLEDGE);
      Message m;
      if (bytes) {
        BytesMessage b = s.createBytesMessage();
        b.writeBytes(text.getBytes("UTF-8"));
        m = b;
      } else {
        m = s.createTextMessage(text);
      }
      s.createProducer(s.createQueue(queue)).send(m);
      return queue;
    } finally {
      c.close();
    }
  }

  /** Takes one message as another system: its class, text and the names of its properties; "none" after the wait. */
  public static String take(String queue, int millis) throws Exception {
    Connection c = new ActiveMQConnectionFactory(url).createConnection();
    try {
      c.start();
      Session s = c.createSession(false, Session.AUTO_ACKNOWLEDGE);
      MessageConsumer r = s.createConsumer(s.createQueue(queue));
      Message m = r.receive(millis);
      if (m == null) return "none";
      String kind = m instanceof javax.jms.TextMessage ? "text " + ((javax.jms.TextMessage) m).getText()
          : m instanceof BytesMessage ? "bytes" : m.getClass().getSimpleName();
      return kind + " mode=" + m.getJMSDeliveryMode() + " corr=" + (m.getJMSCorrelationID() != null) + " props="
          + new java.util.TreeSet<Object>(java.util.Collections.list(m.getPropertyNames()));
    } finally {
      c.close();
    }
  }

  public static String saw(String what) { seen.add(what); return what; }

  public static int count(String what) { return (int) seen.stream().filter(what::equals).count(); }

  public static String sleep(int millis) throws Exception { Thread.sleep(millis); return ""; }
}
