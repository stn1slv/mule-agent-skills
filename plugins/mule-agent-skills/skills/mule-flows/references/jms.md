# JMS

Measured with JMS connector 1.10.6 and ActiveMQ brokers 5.15.4 and 5.19.8 on Mule 4.9.22 (probe `jms`), unless a line says otherwise. Other brokers were not measured. JMS connector 2.0.3 needs Mule 4.10 or later (its metadata).

## What a message looks like

- **A message of another system is plain text.** The Mule connector writes the content type into the property `MM_MESSAGE_CONTENT_TYPE` and reads it back, so JSON from another Mule application arrives as JSON. Another system does not send this property: its JSON is a String, and `payload.id` fails with `MULE:EXPRESSION`. Set `inboundContentType="application/json"` on `jms:listener`, or `contentType` on `jms:consume`. Both worked for text and for bytes messages.
- **Names in the attributes:** `attributes.headers.correlationId`, `attributes.headers.messageId`, `attributes.headers.redelivered`, and `attributes.properties.userProperties.NAME` for the properties that the sender set. `attributes.correlationId` and `attributes.properties.NAME` are null.
- **A dash in a property name becomes an underscore**, without an error: `"x-shop"` arrives as `x_shop`. Agree names of letters, digits and underscores with the receiver.
- `jms:publish` sends a correlation ID by default, also when you set none.

## Lost messages

- **A published message is not persistent by default** (delivery mode 1, measured). By the JMS specification, the broker may lose such a message when it stops. When the message must not be lost, set it in the configuration:

```xml
<jms:config name="jms">
  <jms:active-mq-connection>
    <jms:factory-configuration brokerUrl="${jms.url}" maxRedelivery="3"/>
  </jms:active-mq-connection>
  <jms:producer-config persistentDelivery="true"/>
</jms:config>
```

- What happens to the message when the listener flow fails:

| Listener | The flow runs | Then |
|---|---|---|
| default (`ackMode` `AUTO`) | once | the broker's dead-letter queue (`ActiveMQ.DLQ`) |
| `maxRedelivery="2"` in `jms:factory-configuration` | 3 times | dead-letter queue |
| `maxRedelivery="2"` only in `jms:consumer-config` | once | dead-letter queue: with ActiveMQ the value of `jms:factory-configuration` decides |
| `maxRedelivery="2"` in `jms:factory-configuration` and `transactionalAction="ALWAYS_BEGIN"` | 3 times | dead-letter queue |
| the same `maxRedelivery`, `<redelivery-policy maxRedeliveryCount="1" idExpression="#[attributes.headers.messageId]"/>` | 2 times | `REDELIVERY_EXHAUSTED` reaches the error handler of the flow, which can store the message |
| `ackMode="IMMEDIATE"` | once | **lost**, not in the dead-letter queue |
| catch-all `on-error-continue` | once | **gone**: for the broker the message was handled |
| `ackMode="MANUAL"` without `jms:ack` | once | not in the dead-letter queue and not delivered again within 5 seconds |

  `redeliveryDelay` in `jms:factory-configuration` is the pause between two attempts (schema default: 1000 ms).

- With `ackMode="MANUAL"`, call `<jms:ack ackId="#[attributes.ackId]"/>` when the work is done. Keep `attributes.ackId` in a variable first: an operation in between, such as `http:request`, replaces the attributes.
- With `MANUAL`, every path of the flow must end with `jms:ack` or `jms:recover-session`, also the error handler. Otherwise the message stays open, and after many such messages the listener can stop receiving (MuleSoft documentation, not measured). `<jms:recover-session ackId="#[vars.ackId]"/>` in the error handler asks for the message again.

## Errors

| What happened | Error type |
|---|---|
| `jms:consume` finds no message within `maximumWait` (schema default: 10 seconds) | `JMS:TIMEOUT`, not a null payload. An empty queue is often no error: handle this type |
| `jms:publish-consume` gets no reply in time | `JMS:TIMEOUT` |
| The flow that should reply fails | it sends no reply, so the caller gets `JMS:TIMEOUT`. Catch the error in that flow and reply with an error body when the caller must know |
| No broker at the address | `JMS:CONNECTIVITY` |

For transactions and redelivery policies in general, see [transactions-and-restarts.md](transactions-and-restarts.md).
