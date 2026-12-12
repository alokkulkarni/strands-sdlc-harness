using Monolith.Orders;

namespace Monolith.Billing;

public sealed class InvoiceService(InvoiceRepository invoices, OrderRepository orders)
{
    /// <summary>VAT at 20%, rounded half away from zero to the penny on the invoice total, not per line.</summary>
    public const decimal VatRate = 0.20m;

    public (decimal Net, decimal Vat) Invoice(string id, string order)
    {
        var net = orders.Lines(order).Sum(l => l.Quantity * l.UnitPrice);
        var vat = Math.Round(net * VatRate, 2, MidpointRounding.AwayFromZero);
        invoices.Add(id, order, invoices.CustomerOf(order), net, vat);
        return (net, vat);
    }
}
