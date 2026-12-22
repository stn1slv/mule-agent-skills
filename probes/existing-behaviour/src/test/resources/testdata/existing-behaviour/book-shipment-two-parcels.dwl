{
  reply: { shipment: "S1" },
  calls: [ { call: "POST /shipments", headers: { "x-api-key": "test-only" }, body: { order: "A1", parcels: [ { weight: 2 }, { weight: 3.5 } ] } } ]
}
