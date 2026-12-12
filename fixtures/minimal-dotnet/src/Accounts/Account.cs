namespace Accounts;

/// <summary>An account as the accounts API returns it; money as decimal, never double.</summary>
public sealed record Account(long Id, string Owner, decimal Balance, string Currency);
