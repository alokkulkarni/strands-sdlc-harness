# sample-monolith-dotnet

An order-to-cash monolith on .NET 8 (M12 test 4, REQ-MIG-007): five projects over one database, data access as SQL
strings through `ISql`, so `harness re deps` can see which code reads and writes which table.

| Project | Writes | Reads |
|---|---|---|
| `src/Orders` | `orders`, `order_lines`, `customers` (last order) | `order_lines` |
| `src/Billing` (references Orders) | `invoices`, `customers` (balance) | `orders` |
| `src/Inventory` | `stock` | `products`, `order_lines` |
| `src/Data` | — (the `ISql` seam every project uses) | — |
| `src/Web` (references all) | — (the checkout facade) | — |

`customers` is written by two projects: the shared table a decomposition has to resolve. `db/schema.sql` defines the
tables. `dotnet test tests/Monolith.Tests` runs the behaviour the services keep (order totals, invoice VAT rounding,
stock reservation) against a recording `ISql` fake.
