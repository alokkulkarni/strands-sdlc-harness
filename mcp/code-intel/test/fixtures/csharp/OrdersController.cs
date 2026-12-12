using Acme.Orders.Data;
using Microsoft.AspNetCore.Mvc;

namespace Acme.Orders;

[ApiController]
[Route("api/[controller]")]
public class OrdersController : ControllerBase
{
    private readonly OrderStore _store;

    public OrdersController(OrderStore store) => _store = store;

    [HttpGet("{id}")]
    public string Get(long id) => _store.Find(id);
}
