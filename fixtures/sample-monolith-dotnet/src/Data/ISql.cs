namespace Monolith.Data;

/// <summary>The one seam to the database: every project's SQL goes through it.</summary>
public interface ISql
{
    int Execute(string sql, IReadOnlyDictionary<string, object> args);

    IReadOnlyList<IReadOnlyDictionary<string, object>> Query(string sql, IReadOnlyDictionary<string, object> args);
}
