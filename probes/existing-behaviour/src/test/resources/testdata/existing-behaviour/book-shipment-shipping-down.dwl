{
  result: "HTTP:SERVICE_UNAVAILABLE",
  reply: { code: "INTERNAL", message: "SERVICE_UNAVAILABLE" },
  calls: [ { call: "POST /shipments", headers: { "x-api-key": "test-only" }, body: { order: "A1", parcels: [ { weight: 2 } ] } } ]
}
