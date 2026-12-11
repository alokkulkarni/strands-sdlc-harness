package characterisation;

import java.nio.file.Path;

/**
 * The one seam between the characterisation scenarios and a system under test (SDD 06 §3): the same scenarios run
 * against the legacy program now and the target later. A batch adapter reads an ACCTREC input file and writes an
 * INTREC output file, the fixed-width layouts of the copybooks, which stay the boundary until consumers move
 * (SDD 06 §5).
 */
public interface BatchAdapter {
  /** The adapter's name, as -Dcharacterisation.adapter names it. */
  String name();

  /** Runs the batch on {@code input}, writing {@code output}; {@code work} is a scratch directory of its own. */
  void run(Path input, Path output, Path work) throws Exception;
}
