import com.mulesoft.mule.framework.api.MuleFramework;
import com.mulesoft.mule.framework.api.dsl.xml.Schema;
import java.io.File;
import java.nio.file.Files;
import java.nio.file.Path;
import org.mule.maven.client.api.model.MavenConfiguration;
import org.mule.runtime.api.meta.MuleVersion;

/**
 * Writes the schemas of the Mule runtime and of connectors, as the Mule Maven plugin generates them. mule_schema.py
 * runs it with the classes of that plugin: OUT RUNTIME FRAMEWORK VERSION REPOSITORY group:artifact:version...
 */
class MuleSchemas {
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
        }
      } catch (Exception | LinkageError e) {
        Throwable cause = e;
        while (cause.getCause() != null) cause = cause.getCause();
        System.out.println("failed " + args[i] + " " + String.valueOf(cause.getMessage()).split("\n")[0]);
      }
    }
    System.exit(0); // threads of the framework stay alive
  }

  private static void write(Path folder, Schema schema) throws Exception {
    if (schema.getContent() == null) return;
    Files.createDirectories(folder);
    Files.writeString(folder.resolve(Path.of(schema.getFileName()).getFileName()), schema.getContent());
  }
}
