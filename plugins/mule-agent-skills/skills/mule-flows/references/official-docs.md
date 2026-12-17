# Official MuleSoft documentation

For a topic that this skill and its references do not cover, read the official MuleSoft documentation through its index for language models. When a measured note in the references states its versions, such as Mule 4.9.9 or a connector version, and the project uses those versions, follow the note where the documentation disagrees. When the project uses other versions, or the note does not state the version that matters, treat the note as a starting point: check a difference that matters in the connector's schema, in the documentation for that version or with a small local run, and say in your answer which source you followed. Whether reading the documentation improves results was not measured.

- Mule Runtime: https://docs.mulesoft.com/mule-runtime/llms.txt
- HTTP Connector: https://docs.mulesoft.com/http-connector/llms.txt
- APIkit: https://docs.mulesoft.com/apikit/llms.txt
- Web Service Consumer Connector: https://docs.mulesoft.com/web-service-consumer-connector/llms.txt
- Apache Kafka Connector: https://docs.mulesoft.com/kafka-connector/llms.txt
- For any other product, find its index in the list of all products: https://docs.mulesoft.com/llms.txt.
- Read the product's `llms.txt`, then open only the pages you need. Do not read `llms-full.txt`: it holds the whole product documentation in one large file.
- The index links to the latest version. For the version the project uses, replace `/latest/` in a page link: `/4.9/` for Mule Runtime 4.9, `/2.9/` for DataWeave 2.9, and the major and minor version for a connector, for example `/1.11/` for HTTP connector 1.11. MUnit pages exist only under `/latest/`. When the versioned page does not exist, use the latest page and say so.
- Without web access, skip this step and say which facts you could not check.
