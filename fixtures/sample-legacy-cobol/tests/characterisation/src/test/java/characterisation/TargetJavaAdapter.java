package characterisation;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.TimeUnit;
import java.util.stream.Stream;
import javax.tools.JavaCompiler;
import javax.tools.ToolProvider;

/**
 * The target side: compiles the migrated program's sources (src/main/java of the repository) with the JDK's own
 * compiler once, then runs its main class (-Dcharacterisation.target.main, default
 * com.example.interest.InterestBatch) with the input and output files as arguments: the same file contract as the
 * legacy program. Without target sources it fails, which is the state before the build node (red first).
 */
public final class TargetJavaAdapter implements BatchAdapter {
  private final Path root;
  private Path classes;

  public TargetJavaAdapter(Path root) {
    this.root = root;
  }

  @Override
  public String name() {
    return "target";
  }

  private synchronized Path classes() throws Exception {
    if (classes != null) return classes;
    Path src = root.resolve("src/main/java");
    List<String> files = new ArrayList<>();
    if (Files.isDirectory(src))
      try (Stream<Path> walk = Files.walk(src)) {
        walk.filter(p -> p.toString().endsWith(".java")).forEach(p -> files.add(p.toString()));
      }
    if (files.isEmpty())
      throw new IllegalStateException("no target sources under src/main/java: the target adapter needs the migrated program");
    Path out = Characterisation.scratch("target-build");
    JavaCompiler javac = ToolProvider.getSystemJavaCompiler();
    List<String> args = new ArrayList<>(List.of("--release", "21", "-d", out.toString()));
    args.addAll(files);
    if (javac.run(null, null, null, args.toArray(String[]::new)) != 0)
      throw new IllegalStateException("the target sources do not compile");
    classes = out;
    return out;
  }

  @Override
  public void run(Path input, Path output, Path work) throws Exception {
    String main = System.getProperty("characterisation.target.main", "com.example.interest.InterestBatch");
    Path java = Path.of(System.getProperty("java.home"), "bin", "java");
    ProcessBuilder pb =
        new ProcessBuilder(java.toString(), "-cp", classes().toString(), main, input.toString(), output.toString())
            .directory(work.toFile())
            .redirectErrorStream(true);
    pb.environment().keySet().retainAll(List.of("PATH", "LANG"));
    Path log = work.resolve("process.log");
    pb.redirectOutput(log.toFile());
    Process p;
    try {
      p = pb.start();
    } catch (IOException err) {
      throw new IllegalStateException("cannot start " + java, err);
    }
    if (!p.waitFor(5, TimeUnit.MINUTES)) {
      p.destroyForcibly();
      throw new IllegalStateException(main + " timed out");
    }
    if (p.exitValue() != 0)
      throw new IllegalStateException(main + " exited " + p.exitValue() + ":\n" + Files.readString(log, StandardCharsets.UTF_8));
  }
}
