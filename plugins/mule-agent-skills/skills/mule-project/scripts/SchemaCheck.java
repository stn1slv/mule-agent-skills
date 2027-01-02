import java.io.File;
import java.io.StringReader;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import javax.xml.XMLConstants;
import javax.xml.parsers.SAXParserFactory;
import javax.xml.stream.XMLInputFactory;
import javax.xml.stream.XMLStreamConstants;
import javax.xml.stream.XMLStreamException;
import javax.xml.stream.XMLStreamReader;
import org.xml.sax.InputSource;
import org.xml.sax.SAXException;
import org.xml.sax.SAXParseException;
import org.xml.sax.helpers.DefaultHandler;

/**
 * Validates configuration files as Mule does, by the schemaLocation of each file. mule_schema.py runs it:
 * SchemaCheck FOLDER... -- FILE... Prints file, line and message, separated by tabs. A schema comes only from the
 * folders. What an unknown schema would allow is not judged.
 */
class SchemaCheck {
  public static void main(String[] args) throws Exception {
    Map<String, Path> schemas = new HashMap<>();
    int i = 0;
    for (; !args[i].equals("--"); i++) {
      try (var files = Files.list(Path.of(args[i]))) {
        files.forEach(file -> schemas.put(file.getFileName().toString(), file));
      }
    }
    SAXParserFactory factory = SAXParserFactory.newInstance();
    factory.setNamespaceAware(true);
    factory.setValidating(true);
    factory.setFeature("http://apache.org/xml/features/disallow-doctype-decl", true);
    for (i++; i < args.length; i++) {
      var parser = factory.newSAXParser();
      Handler handler = new Handler(schemas, namespaces(Path.of(args[i])));
      String broken = null;
      parser.setProperty("http://java.sun.com/xml/jaxp/properties/schemaLanguage", "http://www.w3.org/2001/XMLSchema");
      try {
        parser.parse(new File(args[i]), handler);
      } catch (SAXParseException e) {
        broken = e.getLineNumber() + "\tnot well-formed: " + e.getMessage();
      } catch (SAXException | java.io.IOException e) { // such as bytes that are not UTF-8
        broken = "1\tnot well-formed: " + e.getMessage();
      }
      if (broken != null) handler.found.add(broken.replaceAll("[\\r\\n]+", " "));
      for (String found : handler.found) System.out.println(args[i] + "\t" + found);
    }
  }

  /** The namespace of each URL in the xsi:schemaLocation of the root element. */
  private static Map<String, String> namespaces(Path file) throws Exception {
    Map<String, String> found = new HashMap<>();
    XMLInputFactory factory = XMLInputFactory.newInstance();
    factory.setProperty(XMLInputFactory.SUPPORT_DTD, false);
    factory.setProperty(XMLInputFactory.IS_SUPPORTING_EXTERNAL_ENTITIES, false);
    try (var in = Files.newInputStream(file)) {
      XMLStreamReader reader = factory.createXMLStreamReader(in);
      while (reader.hasNext() && reader.next() != XMLStreamConstants.START_ELEMENT) {}
      String pairs = reader.isStartElement()
          ? reader.getAttributeValue(XMLConstants.W3C_XML_SCHEMA_INSTANCE_NS_URI, "schemaLocation") : null;
      String[] words = pairs == null ? new String[0] : pairs.trim().split("\\s+");
      for (int i = 0; i + 1 < words.length; i += 2) found.put(words[i + 1], words[i]);
    } catch (XMLStreamException e) {
      // not well-formed: the parser says so
    }
    return found;
  }

  private static String escaped(String text) {
    return text.replace("&", "&amp;").replace("<", "&lt;").replace("'", "&apos;");
  }

  private static class Handler extends DefaultHandler {
    private final Map<String, Path> schemas;
    private final Map<String, String> namespaces;
    private final Set<String> unknown = new HashSet<>();
    final List<String> found = new ArrayList<>();

    Handler(Map<String, Path> schemas, Map<String, String> namespaces) {
      this.namespaces = namespaces;
      this.schemas = schemas;
    }

    @Override
    public InputSource resolveEntity(String publicId, String systemId) throws java.io.IOException {
      String name = systemId.substring(systemId.lastIndexOf('/') + 1);
      Path schema = schemas.get(name.equals("mule.xsd") ? "mule-core.xsd" : name);
      InputSource source;
      if (schema == null) {
        // For an import inside a schema, the namespace of Mule's URLs: .../schema/mule/NAME/current/mule-NAME.xsd
        String namespace = namespaces.getOrDefault(systemId, systemId.replaceFirst("/[^/]+/[^/]+$", ""));
        unknown.add(namespace);
        source = new InputSource(new StringReader(
            "<schema xmlns='http://www.w3.org/2001/XMLSchema' targetNamespace='" + escaped(namespace) + "'/>"));
      } else {
        source = new InputSource(Files.newInputStream(schema));
      }
      source.setSystemId(systemId);
      return source;
    }

    @Override
    public void error(SAXParseException e) {
      String message = e.getMessage();
      if (message.startsWith("cvc-") && unknown.stream().noneMatch(name -> message.contains('"' + name + '"'))) {
        found.add(e.getLineNumber() + "\t" + message.replaceAll("\\s+", " "));
      }
    }

    @Override
    public void fatalError(SAXParseException e) throws SAXException {
      throw e;
    }
  }
}
