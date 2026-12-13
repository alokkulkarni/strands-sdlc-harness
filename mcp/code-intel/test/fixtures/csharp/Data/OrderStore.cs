namespace Acme.Orders.Data;

public class OrderStore : IOrderStore
{
    public string Find(long id) => _db.QuerySingle<string>("SELECT item FROM orders WHERE id = @id", new { id });
}

public interface IOrderStore
{
    string Find(long id);
}
