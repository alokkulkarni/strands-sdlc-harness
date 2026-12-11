using Monolith.Data;

namespace Monolith.Inventory;

public sealed class StockRepository(ISql sql)
{
    public const string Reserve = "UPDATE stock SET on_hand = on_hand - @quantity WHERE sku = @sku AND on_hand >= @quantity";
    public const string SelectProduct = "SELECT sku, name FROM products WHERE sku = @sku";
    public const string SelectOrderLines = "SELECT sku, quantity FROM order_lines WHERE order_id = @order";

    /// <summary>Reserves every line of an order; false (and nothing more reserved) at the first line out of stock.</summary>
    public bool ReserveOrder(string order)
    {
        foreach (var line in sql.Query(SelectOrderLines, new Dictionary<string, object> { ["order"] = order }))
        {
            if (sql.Query(SelectProduct, new Dictionary<string, object> { ["sku"] = line["sku"] }).Count == 0)
            {
                return false;
            }
            if (sql.Execute(Reserve, new Dictionary<string, object> { ["sku"] = line["sku"], ["quantity"] = line["quantity"] }) == 0)
            {
                return false;
            }
        }
        return true;
    }
}
