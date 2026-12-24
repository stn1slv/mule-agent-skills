package com.example.probe;

import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.Properties;
import java.util.concurrent.ConcurrentHashMap;
import java.util.function.Supplier;
import org.apache.kafka.clients.admin.Admin;
import org.apache.kafka.clients.admin.AlterConfigOp;
import org.apache.kafka.clients.admin.ConfigEntry;
import org.apache.kafka.clients.admin.ConsumerGroupListing;
import org.apache.kafka.clients.admin.NewTopic;
import org.apache.kafka.clients.consumer.ConsumerRecord;
import org.apache.kafka.clients.consumer.KafkaConsumer;
import org.apache.kafka.clients.producer.KafkaProducer;
import org.apache.kafka.clients.producer.ProducerRecord;
import org.apache.kafka.common.TopicPartition;
import org.apache.kafka.common.config.ConfigResource;
import org.apache.kafka.common.header.Header;

/** Topics and records on the broker, and what the listener flows of the probe received. */
public class Broker {
  private static final String OWN = "mas-probe-binary-kafka-";  // only names with this prefix are ever deleted
  private static final Map<String, List<String>> seen = new ConcurrentHashMap<>();
  private static final Map<String, Integer> attempts = new ConcurrentHashMap<>();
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

  /** maximumBytes: the largest record batch that the topic accepts. */
  public static String topic(String name, int maximumBytes) throws Exception {
    NewTopic topic = new NewTopic(full(name), 1, (short) 1);
    admin.createTopics(List.of(topic.configs(Map.of("max.message.bytes", "" + maximumBytes)))).all().get();
    return name;
  }

  /** Counts the attempts of a flow, and lets the topic accept every record from the second one on. */
  public static int attempt(String name) throws Exception {
    int now = attempts.merge(name, 1, Integer::sum);
    if (now == 2) {
      ConfigResource topic = new ConfigResource(ConfigResource.Type.TOPIC, full(name));
      AlterConfigOp larger = new AlterConfigOp(new ConfigEntry("max.message.bytes", "1000000"), AlterConfigOp.OpType.SET);
      admin.incrementalAlterConfigs(Map.of(topic, List.of(larger))).all().get();
      Thread.sleep(1000);
    }
    return now;
  }

  public static String send(String name, String value) throws Exception {
    ProducerRecord<String, String> record = new ProducerRecord<>(full(name), 0, "k", value);
    record.headers().add("x-a", "A".getBytes(StandardCharsets.UTF_8));
    producer.send(record).get();
    return value;
  }

  /** The records of a topic, waiting up to 10 seconds for the number: key/value/x-a, one after the other. */
  public static String read(String name, int count) {
    Properties p = new Properties();
    p.put("bootstrap.servers", System.getProperty("kafka.bootstrap"));
    p.put("key.deserializer", "org.apache.kafka.common.serialization.StringDeserializer");
    p.put("value.deserializer", "org.apache.kafka.common.serialization.StringDeserializer");
    List<String> found = new ArrayList<>();
    try (KafkaConsumer<String, String> consumer = withClientLoader(() -> new KafkaConsumer<>(p))) {
      TopicPartition partition = new TopicPartition(full(name), 0);
      consumer.assign(List.of(partition));
      consumer.seekToBeginning(List.of(partition));
      long end = System.currentTimeMillis() + 10_000;
      while (found.size() < count && System.currentTimeMillis() < end) {
        for (ConsumerRecord<String, String> record : consumer.poll(Duration.ofMillis(200))) {
          Header header = record.headers().lastHeader("x-a");
          String value = record.value() == null || record.value().length() < 20 ? record.value() : "long";
          Header other = record.headers().lastHeader("x-b");
          found.add(record.key() + "/" + value + "/" + text(header) + (other == null ? "" : "/" + text(other)));
        }
      }
    }
    return String.join(" ", found);
  }

  private static String text(Header header) {
    return header == null ? "none" : new String(header.value(), StandardCharsets.UTF_8);
  }

  /** Called by the listener flows. */
  public static String see(String name, String value) {
    seen.computeIfAbsent(name, k -> java.util.Collections.synchronizedList(new ArrayList<>())).add(value);
    return value;
  }

  /** Waits for the first record of a listener flow up to the given time, and returns all received so far. */
  public static String waitSeen(String name, int millis) throws Exception {
    long end = System.currentTimeMillis() + millis;
    while (seen.getOrDefault(name, List.of()).isEmpty() && System.currentTimeMillis() < end) {
      Thread.sleep(50);
    }
    return String.join(",", new ArrayList<>(seen.getOrDefault(name, List.of())));  // a listener can still add to it
  }
}
