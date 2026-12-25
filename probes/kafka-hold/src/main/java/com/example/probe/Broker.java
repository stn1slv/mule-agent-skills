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

/** Topics, records and committed offsets on the broker, a target that is down for a time, and the calls that it got. */
public class Broker {
  private static final String OWN = "mas-probe-hold-kafka-";  // only names with this prefix are ever deleted
  private static final Map<String, List<String>> seen = new ConcurrentHashMap<>();
  private static final Map<String, List<Long>> times = new ConcurrentHashMap<>();
  private static final Map<String, AtomicInteger> calls = new ConcurrentHashMap<>();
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

  /** One call of the target. It is down for the first calls with a value that starts with "bad". */
  public static String call(String name, String value, int down) {
    int n = calls.computeIfAbsent(name + value, k -> new AtomicInteger()).incrementAndGet();
    note(name, value);
    return value.startsWith("bad") && n <= down ? "down" : "ok";
  }

  /** The target is down for the calls 1, 2 and 4, and refuses the record at every other call. */
  public static String refuse(String name, String value) {
    int n = calls.computeIfAbsent(name + value, k -> new AtomicInteger()).incrementAndGet();
    note(name, value);
    return !value.startsWith("bad") ? "ok" : n == 1 || n == 2 || n == 4 ? "down" : "refused";
  }

  /** Counts how often an expression with this call is read, and gives a delay that grows. */
  public static int delay(String name) {
    return 1000 * calls.computeIfAbsent(name, k -> new AtomicInteger()).incrementAndGet();
  }

  public static String note(String name, String value) {
    seen.computeIfAbsent(name, k -> java.util.Collections.synchronizedList(new ArrayList<>())).add(value);
    times.computeIfAbsent(name, k -> java.util.Collections.synchronizedList(new ArrayList<>())).add(System.nanoTime());
    return value;
  }

  /** Waits up to 60 seconds until the value came, and returns everything that came until then and shortly after. */
  public static String waitFor(String name, String last) throws Exception {
    long end = System.currentTimeMillis() + 60_000;
    while (!seen.getOrDefault(name, List.of()).contains(last) && System.currentTimeMillis() < end) {
      Thread.sleep(50);
    }
    Thread.sleep(1500);
    return String.join(",", new ArrayList<>(seen.getOrDefault(name, List.of())));
  }

  /** The seconds between two calls, rounded. */
  public static String gaps(String name) {
    List<Long> all = new ArrayList<>(times.getOrDefault(name, List.of()));
    List<String> gaps = new ArrayList<>();
    for (int i = 1; i < all.size(); i++) {
      gaps.add(String.valueOf(Math.round((all.get(i) - all.get(i - 1)) / 1e9)));
    }
    return String.join(",", gaps);
  }
}
