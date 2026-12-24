package com.example.probe;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.Properties;
import java.util.TreeMap;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.function.Supplier;
import org.apache.kafka.clients.admin.Admin;
import org.apache.kafka.clients.admin.ConsumerGroupListing;
import org.apache.kafka.clients.admin.NewTopic;
import org.apache.kafka.clients.consumer.OffsetAndMetadata;
import org.apache.kafka.clients.producer.KafkaProducer;
import org.apache.kafka.clients.producer.ProducerRecord;
import org.apache.kafka.common.TopicPartition;

/** Topics, records and committed offsets on the broker, and what the listener flows of the probe received. */
public class Broker {
  private static final String OWN = "mas-probe-kafka-";  // only names with this prefix are ever deleted
  private static final Map<String, List<String>> seen = new ConcurrentHashMap<>();
  private static final Map<String, Integer> pauses = new ConcurrentHashMap<>();
  private static final Map<String, AtomicInteger> running = new ConcurrentHashMap<>();
  private static final Map<String, Integer> mostAtOnce = new ConcurrentHashMap<>();
  private static Admin admin;
  private static KafkaProducer<String, String> producer;

  /** Connects, and deletes what earlier runs left: a group can be deleted only after its members are gone. */
  public static String start() throws Exception {
    Properties p = new Properties();
    p.put("bootstrap.servers", System.getProperty("kafka.bootstrap"));
    p.put("acks", "all");
    p.put("key.serializer", "org.apache.kafka.common.serialization.StringSerializer");
    p.put("value.serializer", "org.apache.kafka.common.serialization.StringSerializer");
    admin = withClientLoader(() -> Admin.create(p));
    producer = withClientLoader(() -> new KafkaProducer<>(p));
    deleteOwn();
    return "started";
  }

  public static String stop() throws Exception {
    deleteOwn();
    producer.close();
    admin.close();
    return "stopped";
  }

  private static void deleteOwn() throws Exception {
    List<String> topics = new ArrayList<>(admin.listTopics().names().get());
    topics.removeIf(t -> !t.startsWith(OWN));
    admin.deleteTopics(topics).all().get();
    for (ConsumerGroupListing group : admin.listConsumerGroups().all().get()) {
      if (group.groupId().startsWith(OWN)) {
        try {
          admin.deleteConsumerGroups(List.of(group.groupId())).all().get();
        } catch (java.util.concurrent.ExecutionException stillInUse) {
          // The listeners of this run are still members: the next run deletes the group.
        }
      }
    }
  }

  private static <T> T withClientLoader(Supplier<T> create) {
    Thread thread = Thread.currentThread();
    ClassLoader before = thread.getContextClassLoader();
    thread.setContextClassLoader(Admin.class.getClassLoader());
    try {
      return create.get();
    } finally {
      thread.setContextClassLoader(before);
    }
  }

  private static String full(String name) {
    return System.getProperty("kafka.prefix") + "." + name;
  }

  public static String topic(String name, int partitions) throws Exception {
    admin.createTopics(List.of(new NewTopic(full(name), partitions, (short) 1))).all().get();
    return name;
  }

  public static String send(String name, int partition, String values) throws Exception {
    for (String value : values.split(",")) {
      producer.send(new ProducerRecord<>(full(name), partition, "k", value)).get();
    }
    return values;
  }

  /** Sends one record in a transaction that is aborted, then one in a transaction that is committed. */
  public static String sendTransactions(String name, String aborted, String committed) throws Exception {
    Properties p = new Properties();
    p.put("bootstrap.servers", System.getProperty("kafka.bootstrap"));
    p.put("transactional.id", full(name));
    p.put("key.serializer", "org.apache.kafka.common.serialization.StringSerializer");
    p.put("value.serializer", "org.apache.kafka.common.serialization.StringSerializer");
    try (KafkaProducer<String, String> transactional = withClientLoader(() -> new KafkaProducer<>(p))) {
      transactional.initTransactions();
      transactional.beginTransaction();
      transactional.send(new ProducerRecord<>(full(name), 0, "k", aborted)).get();
      transactional.abortTransaction();
      transactional.beginTransaction();
      transactional.send(new ProducerRecord<>(full(name), 0, "k", committed)).get();
      transactional.commitTransaction();
    }
    return name;
  }

  /** How often a listener flow received the value. */
  public static int count(String name, String value) {
    int count = 0;
    for (String one : new ArrayList<>(seen.getOrDefault(name, List.of()))) {
      if (one.equals(value)) count++;
    }
    return count;
  }

  /**
   * Waits up to 90 seconds until the value came and then did not come for the given time, and returns how often it came.
   * A record without a commit comes again until maximumPollingInterval ends. The Kafka client measures the same time, and
   * when it is first, the consumer joins the group again and the record comes for another interval.
   */
  public static int waitQuiet(String name, String value, int millis) throws Exception {
    long end = System.currentTimeMillis() + 90_000;
    int count = count(name, value);
    long since = System.currentTimeMillis();
    while ((count == 0 || System.currentTimeMillis() - since < millis) && System.currentTimeMillis() < end) {
      Thread.sleep(100);
      int now = count(name, value);
      if (now != count) {
        count = now;
        since = System.currentTimeMillis();
      }
    }
    return count;
  }

  /** The committed offsets of the group with the topic's name, such as {0=5}. */
  public static String committed(String name) throws Exception {
    Map<Integer, Long> offsets = new TreeMap<>();
    Map<TopicPartition, OffsetAndMetadata> all =
        admin.listConsumerGroupOffsets(full(name)).partitionsToOffsetAndMetadata().get();
    all.forEach((partition, offset) -> offsets.put(partition.partition(), offset.offset()));
    return offsets.toString();
  }

  /** Waits up to 30 seconds for the committed offsets, and returns the last ones read. */
  public static String waitCommitted(String name, String expected) throws Exception {
    long end = System.currentTimeMillis() + 30_000;
    String now = committed(name);
    while (!now.equals(expected) && System.currentTimeMillis() < end) {
      Thread.sleep(50);
      now = committed(name);
    }
    return now;
  }

  public static String pause(String name, int millis) {
    pauses.put(name, millis);
    return name;
  }

  /** Called by a listener flow for each record. */
  public static String handle(String name, String value) throws Exception {
    int now = running.computeIfAbsent(name, k -> new AtomicInteger()).incrementAndGet();
    mostAtOnce.merge(name, now, Math::max);
    seen.computeIfAbsent(name, k -> java.util.Collections.synchronizedList(new ArrayList<>())).add(value);
    Thread.sleep(pauses.getOrDefault(name, 0));
    running.get(name).decrementAndGet();
    return value;
  }

  /** Waits up to 30 seconds for the number of records, and returns all records received so far. */
  public static String waitSeen(String name, int count) throws Exception {
    long end = System.currentTimeMillis() + 30_000;
    while (seen.getOrDefault(name, List.of()).size() < count && System.currentTimeMillis() < end) {
      Thread.sleep(50);
    }
    return String.join(",", new ArrayList<>(seen.getOrDefault(name, List.of())));  // a listener can still add to it
  }

  public static int mostAtOnce(String name) {
    return mostAtOnce.getOrDefault(name, 0);
  }

  public static String sleep(int millis) throws Exception {
    Thread.sleep(millis);
    return "ok";
  }
}
