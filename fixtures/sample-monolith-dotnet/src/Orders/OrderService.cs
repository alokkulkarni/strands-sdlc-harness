namespace Monolith.Orders;

public sealed class OrderService(OrderRepository orders)
{
    /// <summary>Places an order and returns its total (quantity times unit price, summed).</summary>
    public decimal Place(string id, string customer, DateTime at, IReadOnlyList<OrderLine> lines)
    {
        if (lines.Count == 0)
        {
            throw new ArgumentException("an order needs at least one line", nameof(lines));
        }
        orders.Add(id, customer, at, lines);
        return lines.Sum(l => l.Quantity * l.UnitPrice);
    }
}
