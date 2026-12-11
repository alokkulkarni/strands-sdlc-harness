using Monolith.Billing;
using Monolith.Inventory;
using Monolith.Orders;

namespace Monolith.Web;

/// <summary>The checkout every channel calls: place the order, reserve its stock, invoice it.</summary>
public sealed class CheckoutFacade(OrderService orders, StockRepository stock, InvoiceService invoices)
{
    public (decimal Net, decimal Vat)? Checkout(string order, string customer, DateTime at, IReadOnlyList<OrderLine> lines)
    {
        orders.Place(order, customer, at, lines);
        if (!stock.ReserveOrder(order))
        {
            return null;
        }
        return invoices.Invoice($"INV-{order}", order);
    }
}
