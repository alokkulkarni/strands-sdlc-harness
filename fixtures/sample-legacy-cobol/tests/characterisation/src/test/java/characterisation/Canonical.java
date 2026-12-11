package characterisation;

/** JSON strings and file names for canonical outputs, without a JSON library. */
public final class Canonical {
  private Canonical() {}

  public static String quote(String s) {
    StringBuilder b = new StringBuilder("\"");
    for (char c : s.toCharArray()) {
      switch (c) {
        case '"' -> b.append("\\\"");
        case '\\' -> b.append("\\\\");
        default -> {
          if (c < 0x20) b.append(String.format("\\u%04x", (int) c));
          else b.append(c);
        }
      }
    }
    return b.append('"').toString();
  }

  /** A case id as a plain file name: letters, digits, dot, dash and underscore, then .json. */
  public static String fileName(String caseId) {
    String safe = caseId.replaceAll("[^A-Za-z0-9._-]", "-");
    return (safe.length() > 120 ? safe.substring(0, 120) : safe) + ".json";
  }
}
