using Monolith.Data;

namespace Monolith.Tests;

/// <summary>Records every statement; answers queries from canned rows keyed by the statement.</summary>
public sealed class FakeSql : ISql
{
    public List<(string Sql, IReadOnlyDictionary<string, object> Args)> Executed { get; } = [];

    public Dictionary<string, List<IReadOnlyDictionary<string, object>>> Rows { get; } = [];

    public Func<string, IReadOnlyDictionary<string, object>, int> Affected { get; set; } = (_, _) => 1;

    public int Execute(string sql, IReadOnlyDictionary<string, object> args)
    {
        Executed.Add((sql, args));
        return Affected(sql, args);
    }

    public IReadOnlyList<IReadOnlyDictionary<string, object>> Query(string sql, IReadOnlyDictionary<string, object> args) =>
        Rows.TryGetValue(sql, out var rows) ? rows : [];
}
