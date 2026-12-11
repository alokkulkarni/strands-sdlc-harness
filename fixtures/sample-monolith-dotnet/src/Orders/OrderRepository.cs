using Monolith.Data;

namespace Monolith.Orders;

public sealed record OrderLine(string Sku, int Quantity, decimal UnitPrice);

public sealed class OrderRepository(ISql sql)
{
    public const string InsertOrder = "INSERT INTO orders (id, customer_id, placed_at) VALUES (@id, @customer, @at)";
    public const string InsertLine = "INSERT INTO order_lines (order_id, sku, quantity, unit_price) VALUES (@order, @sku, @quantity, @price)";
    public const string SelectLines = "SELECT sku, quantity, unit_price FROM order_lines WHERE order_id = @order";
    public const string TouchCustomer = "UPDATE customers SET last_order_at = @at WHERE id = @customer";

    public void Add(string id, string customer, DateTime at, IEnumerable<OrderLine> lines)
    {
        sql.Execute(InsertOrder, new Dictionary<string, object> { ["id"] = id, ["customer"] = customer, ["at"] = at });
        foreach (var line in lines)
        {
            sql.Execute(InsertLine, new Dictionary<string, object>
            {
                ["order"] = id, ["sku"] = line.Sku, ["quantity"] = line.Quantity, ["price"] = line.UnitPrice,
            });
        }
        sql.Execute(TouchCustomer, new Dictionary<string, object> { ["customer"] = customer, ["at"] = at });
    }

    public IReadOnlyList<OrderLine> Lines(string order) =>
        sql.Query(SelectLines, new Dictionary<string, object> { ["order"] = order })
            .Select(r => new OrderLine((string)r["sku"], (int)r["quantity"], (decimal)r["unit_price"]))
            .ToList();
}
