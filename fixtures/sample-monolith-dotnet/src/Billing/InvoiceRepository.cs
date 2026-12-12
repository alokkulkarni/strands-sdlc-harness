using Monolith.Data;

namespace Monolith.Billing;

public sealed class InvoiceRepository(ISql sql)
{
    public const string InsertInvoice = "INSERT INTO invoices (id, order_id, net, vat) VALUES (@id, @order, @net, @vat)";
    public const string ChargeCustomer = "UPDATE customers SET balance = balance + @amount WHERE id = @customer";
    public const string SelectOrder = "SELECT customer_id FROM orders WHERE id = @order";

    public string CustomerOf(string order) =>
        (string)sql.Query(SelectOrder, new Dictionary<string, object> { ["order"] = order })[0]["customer_id"];

    public void Add(string id, string order, string customer, decimal net, decimal vat)
    {
        sql.Execute(InsertInvoice, new Dictionary<string, object> { ["id"] = id, ["order"] = order, ["net"] = net, ["vat"] = vat });
        sql.Execute(ChargeCustomer, new Dictionary<string, object> { ["customer"] = customer, ["amount"] = net + vat });
    }
}
