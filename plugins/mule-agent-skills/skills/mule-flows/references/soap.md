# SOAP services

## Choose the client

The Web Service Consumer connector (`wsc:consume`) builds the envelope and WS-Security headers from a WSDL. It does not support RPC-style WSDLs. Measured on Mule 4.9.9 with versions 1.11.4 and 2.2.5: a WSDL with `<soap:binding style="rpc">` passed `mule_validate.py` and the start, and the first call failed with `WSC:CONNECTIVITY`, "The provided WSDL ... is RPC style, RPC WSDLs are not supported". The error type points to the network, but the cause is the WSDL.

Check the binding style before you choose:

- `style="document"`: use the Web Service Consumer.
- `style="rpc"` on `soap:binding`, or on the `soap:operation` you call (it overrides the binding, WSDL 1.1): send the envelope with the HTTP connector and build it in DataWeave, as below.

## The envelope over HTTP

For RPC/literal, the operation element is in the namespace that the `namespace` attribute of `soap:body` in the WSDL binding names (WSDL 1.1), which can differ from `targetNamespace`. Its parts are not qualified. Build the envelope inside the request's body, so a password in the WS-Security header never becomes the payload (see [flows-and-properties.md](flows-and-properties.md)). SOAP 1.1 needs `Content-Type: text/xml` and a `SOAPAction` header with the value of `soap:operation soapAction` in the WSDL; an empty value is sent as `""`.

```xml
<http:request doc:name="Call order service" method="POST" config-ref="order-service-config" path="${orderService.path}">
  <http:body><![CDATA[#[%dw 2.0
output application/xml writeDeclaration=false
ns soapenv http://schemas.xmlsoap.org/soap/envelope/
ns wsse http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-secext-1.0.xsd
ns svc http://example.com/OrderService.wsdl
---
soapenv#Envelope: {
  soapenv#Header: {
    wsse#Security @(soapenv#mustUnderstand: "1"): {
      wsse#UsernameToken: {
        wsse#Username: p('secure::orderService.username'),
        wsse#Password @("Type": "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-username-token-profile-1.0#PasswordText"): p('secure::orderService.password')
      }
    }
  },
  soapenv#Body: { svc#Cancel: { orderId: vars.orderId, reason: vars.reason } }
}]]]></http:body>
  <http:headers><![CDATA[#[{ "Content-Type": "text/xml; charset=utf-8", "SOAPAction": '""' }]]]></http:headers>
  <http:response-validator>
    <http:success-status-code-validator values="100..599"/>
  </http:response-validator>
</http:request>
```

Measured: this form produced `<svc:Cancel xmlns:svc="...">` with unqualified children, `soapenv:mustUnderstand="1"` on `wsse:Security`, and the password text escaped as XML.

## Reading the reply

- Select the reply by namespace, not by prefix: services answer with `SOAP-ENV:`, `soapenv:` or `S:`. Declare the namespaces and read `payload.soapenv#Envelope.soapenv#Body.svc#CancelResponse`.
- Text read from XML is a String (measured: `"50"`, `"0"`), and an empty element is `null` (measured with `dw_run.py`). Check it with a pattern before you compare or convert it: `(code is String) and (trim(code) matches /-?\d+/)`, then `trim(code) as Number`.
- A SOAP 1.1 fault arrives as HTTP 500 with a fault envelope; in SOAP 1.2, a `Sender` fault is HTTP 400 (SOAP 1.2 specification). With the default response validator a 500 raises `HTTP:INTERNAL_SERVER_ERROR`, and `error.errorMessage.payload` holds the fault XML (measured). A 200 whose body is not XML raises `MULE:EXPRESSION` only when something reads the payload (measured).
- Accept every status (`100..599`, as above) and classify the reply in one place: the HTTP status, then a guarded parse (`try(() -> ...)` from `dw::Runtime`), then the result fields. Faults, HTML error pages from a gateway and bodies that are not XML then take the same tested path.
- Many services report business results inside a 200 reply, as a code field. Map every known code, and send anything else to an "invalid reply" branch (an `otherwise`), so an unknown code never becomes a success.
- Do not copy the fault string or the raw reply into your API's error response; log it at DEBUG if you need it.
