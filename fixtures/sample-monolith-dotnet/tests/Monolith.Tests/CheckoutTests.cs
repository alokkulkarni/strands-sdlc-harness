using Monolith.Billing;
using Monolith.Inventory;
using Monolith.Orders;
using Monolith.Web;
using Xunit;

namespace Monolith.Tests;

public sealed class CheckoutTests
{
    private static readonly DateTime At = new(2026, 11, 2, 9, 0, 0, DateTimeKind.Utc);

    [Fact]
    public void Placing_an_order_writes_the_order_its_lines_and_the_customer_and_returns_the_total()
    {
        var sql = new FakeSql();
        var total = new OrderService(new OrderRepository(sql)).Place("O1", "C1", At, [new("A", 2, 1.25m), new("B", 1, 3.10m)]);
        Assert.Equal(5.60m, total);
        Assert.Equal(
            [OrderRepository.InsertOrder, OrderRepository.InsertLine, OrderRepository.InsertLine, OrderRepository.TouchCustomer],
            sql.Executed.Select(e => e.Sql));
    }

    [Fact]
    public void An_order_without_lines_is_refused()
    {
        var service = new OrderService(new OrderRepository(new FakeSql()));
        Assert.Throws<ArgumentException>(() => service.Place("O1", "C1", At, []));
    }

    [Fact]
    public void Invoice_vat_is_rounded_half_away_from_zero_on_the_total()
    {
        var sql = new FakeSql();
        sql.Rows[OrderRepository.SelectLines] = [Line("A", 1, 0.125m), Line("B", 1, 0.0m)];
        sql.Rows[InvoiceRepository.SelectOrder] = [new Dictionary<string, object> { ["customer_id"] = "C1" }];
        var (net, vat) = new InvoiceService(new InvoiceRepository(sql), new OrderRepository(sql)).Invoice("I1", "O1");
        Assert.Equal(0.125m, net);
        Assert.Equal(0.03m, vat); // 0.025 rounds away from zero
        var charge = sql.Executed.Single(e => e.Sql == InvoiceRepository.ChargeCustomer);
        Assert.Equal(0.155m, charge.Args["amount"]);
    }

    [Fact]
    public void Checkout_stops_before_invoicing_when_stock_is_short()
    {
        var sql = new FakeSql { Affected = (s, _) => s == StockRepository.Reserve ? 0 : 1 };
        sql.Rows[StockRepository.SelectOrderLines] = [new Dictionary<string, object> { ["sku"] = "A", ["quantity"] = 2 }];
        sql.Rows[StockRepository.SelectProduct] = [new Dictionary<string, object> { ["sku"] = "A", ["name"] = "Widget" }];
        var orders = new OrderRepository(sql);
        var facade = new CheckoutFacade(
            new OrderService(orders), new StockRepository(sql), new InvoiceService(new InvoiceRepository(sql), orders));
        Assert.Null(facade.Checkout("O1", "C1", At, [new("A", 2, 1m)]));
        Assert.DoesNotContain(sql.Executed, e => e.Sql == InvoiceRepository.InsertInvoice);
    }

    private static Dictionary<string, object> Line(string sku, int quantity, decimal price) =>
        new() { ["sku"] = sku, ["quantity"] = quantity, ["unit_price"] = price };
}
