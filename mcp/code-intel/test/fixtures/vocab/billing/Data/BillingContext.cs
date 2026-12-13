namespace Billing.Data;

public class BillingContext : DbContext
{
    public DbSet<Invoice> Invoices { get; set; }
    public DbSet<Payment> Payments { get; set; }
    public DbSet<Refund> Refunds { get; set; }

    protected override void OnModelCreating(ModelBuilder modelBuilder)
    {
        modelBuilder.Entity<Payment>().ToTable("payments_v2");
        modelBuilder.Entity<Refund>().ToTable(TableNames.Refunds);
    }
}

[Table("invoice")]
public class Invoice
{
    [Key]
    public int Id { get; set; }

    [Column("total_amount")]
    public decimal Total { get; set; }
}

public class Payment
{
    public int Id { get; set; }
}

public class Refund
{
    public int Id { get; set; }
}
