import com.mulesoft.mule.framework.api.MuleFramework;
import com.mulesoft.mule.framework.api.dsl.xml.Schema;
import java.io.File;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Set;
import java.util.TreeSet;
import org.mule.maven.client.api.model.MavenConfiguration;
import org.mule.metadata.api.model.ArrayType;
import org.mule.metadata.api.model.MetadataType;
import org.mule.metadata.api.model.ObjectType;
import org.mule.metadata.api.model.UnionType;
import org.mule.metadata.api.model.VoidType;
import org.mule.metadata.message.api.MessageMetadataType;
import org.mule.runtime.api.meta.MuleVersion;
import org.mule.runtime.api.meta.model.ExtensionModel;
import org.mule.runtime.api.meta.model.HasOutputModel;
import org.mule.runtime.api.meta.model.operation.OperationModel;
import org.mule.runtime.api.meta.model.source.SourceModel;
import org.mule.runtime.api.meta.model.util.IdempotentExtensionWalker;

/**
 * Writes the schemas of the Mule runtime and of connectors, as the Mule Maven plugin generates them. mule_schema.py
 * runs it with the classes of that plugin: OUT RUNTIME FRAMEWORK VERSION REPOSITORY group:artifact:version...
 * For each connector it also writes returns.tsv: what every operation and source returns as payload and attributes.
 */
class MuleSchemas {
  private static final int MANY = 15; // fields of an object inside an object

  public static void main(String[] args) throws Exception {
    Path out = Path.of(args[0]);
    MavenConfiguration maven = new MavenConfiguration.MavenConfigurationBuilder()
        .localMavenRepositoryLocation(new File(args[4])).offlineMode(true).ignoreArtifactDescriptorRepositories(true)
        .build();
    for (int i = 5; i < args.length; i++) { // one by one: a connector that fails does not stop the others
      String[] plugin = args[i].split(":");
      try (MuleFramework mule = MuleFramework
          .builder(c -> c.withMuleVersion(new MuleVersion(args[3])).fromMuleDistribution(Path.of(args[1])).offline(),
              Path.of(args[2]))
          .usageMode(MuleFramework.UsageMode.EXTENSION_MODELS)
          .fromPlugins(app -> app.withPlugin(plugin[0], plugin[1], plugin[2]).buildPlugin())
          .withMavenConfiguration(maven).build()) {
        for (Schema schema : mule.getXmlDslInfo().getCoreSchemas()) write(out.resolve("mule-" + args[3]), schema);
        for (var model : mule.getExtensionModels()) {
          var from = model.getArtifactCoordinates();
          if (from.isEmpty() || !from.get().getArtifactId().equals(plugin[1])) continue;
          for (Schema schema : mule.getXmlDslInfo().getExtensionSchema(model)) {
            if (schema.getFileName().endsWith(model.getXmlDslModel().getXsdFileName())) {
              write(out.resolve(plugin[1] + "-" + plugin[2]), schema);
            }
          }
          writeOutput(out.resolve(plugin[1] + "-" + plugin[2]), model);
        }
      } catch (Exception | LinkageError e) {
        Throwable cause = e;
        while (cause.getCause() != null) cause = cause.getCause();
        System.out.println("failed " + args[i] + " " + String.valueOf(cause.getMessage()).split("\n")[0]);
      }
    }
    System.exit(0); // threads of the framework stay alive
  }

  private static void writeOutput(Path folder, ExtensionModel model) throws Exception {
    if (!Files.isDirectory(folder)) return; // no schema
    Set<String> lines = new TreeSet<>();
    new IdempotentExtensionWalker() {
      private void add(String name, HasOutputModel component) {
        String element = model.getXmlDslModel().getPrefix() + ":" + name;
        MetadataType payload = component.getOutput().getType();
        MetadataType attributes = component.getOutputAttributes().getType();
        if (!(payload instanceof VoidType)) lines.add(element + "\tpayload\t" + show(payload, 4));
        if (!(attributes instanceof VoidType)) lines.add(element + "\tattributes\t" + show(attributes, 4));
      }

      @Override
      protected void onOperation(OperationModel operation) {
        add(operation.getName(), operation);
      }

      @Override
      protected void onSource(SourceModel source) {
        add(source.getName(), source);
      }
    }.walk(model);
    Files.write(folder.resolve("returns.tsv"), lines);
  }

  /**
   * A type as text, with the fields of an object inside an object when they are few: a certificate of a caller would
   * take more room than all the rest. A message, which has a payload and attributes, costs one level only. The levels
   * end a type that holds itself.
   */
  private static String show(MetadataType type, int levels) {
    if (type instanceof ArrayType) {
      MetadataType item = ((ArrayType) type).getType();
      return (item instanceof MessageMetadataType ? "list of messages " : "list of ") + show(item, levels);
    }
    if (type instanceof UnionType) {
      return String.join(" or ", ((UnionType) type).getTypes().stream().map(t -> show(t, levels)).toList());
    }
    if (type instanceof ObjectType) {
      var all = ((ObjectType) type).getFields();
      if (levels < 1 || all.isEmpty() || levels < 3 && all.size() > MANY) return "object";
      Set<String> names = new TreeSet<>();
      all.forEach(f -> names.add(f.getKey().getName().getLocalPart()));
      boolean message = names.contains("payload") && names.contains("attributes");
      return "{" + String.join(", ", all.stream()
          .map(f -> f.getKey().getName().getLocalPart() + ": " + show(f.getValue(), levels - (message ? 1 : 2))).toList()) + "}";
    }
    return type.getClass().getSimpleName().replaceAll("^Default|Type$", "").toLowerCase();
  }

  private static void write(Path folder, Schema schema) throws Exception {
    if (schema.getContent() == null) return;
    Files.createDirectories(folder);
    Files.writeString(folder.resolve(Path.of(schema.getFileName()).getFileName()), schema.getContent());
  }
}
