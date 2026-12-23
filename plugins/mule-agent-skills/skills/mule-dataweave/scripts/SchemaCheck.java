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
import javax.xml.parsers.SAXParserFactory;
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
      parser.setProperty("http://java.sun.com/xml/jaxp/properties/schemaLanguage", "http://www.w3.org/2001/XMLSchema");
      try {
        Handler handler = new Handler(schemas);
        parser.parse(new File(args[i]), handler);
        for (String found : handler.found) System.out.println(args[i] + "\t" + found);
      } catch (SAXException e) {
        // not well-formed or with a DOCTYPE: mule_lint reports it
      }
    }
  }

  private static class Handler extends DefaultHandler {
    private final Map<String, Path> schemas;
    private final Set<String> unknown = new HashSet<>();
    final List<String> found = new ArrayList<>();

    Handler(Map<String, Path> schemas) {
      this.schemas = schemas;
    }

    @Override
    public InputSource resolveEntity(String publicId, String systemId) throws java.io.IOException {
      String name = systemId.substring(systemId.lastIndexOf('/') + 1);
      Path schema = schemas.get(name.equals("mule.xsd") ? "mule-core.xsd" : name);
      InputSource source;
      if (schema == null) {
        // The namespace that Mule uses for this URL: .../schema/mule/NAME/current/mule-NAME.xsd
        String namespace = systemId.replaceFirst("/[^/]+/[^/]+$", "");
        unknown.add(namespace);
        source = new InputSource(new StringReader(
            "<schema xmlns='http://www.w3.org/2001/XMLSchema' targetNamespace='" + namespace.replace("'", "") + "'/>"));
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
