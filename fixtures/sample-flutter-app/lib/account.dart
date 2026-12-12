/// An account as sample-java-service returns it (GET /api/accounts/{id}).
class Account {
  const Account({
    required this.id,
    required this.owner,
    required this.balance,
    required this.currency,
  });

  final int id;
  final String owner;

  /// Decimal amount as a string (e.g. "1250.50"), never a double: money keeps its precision.
  final String balance;
  final String currency;
}

/// Reads accounts; the app's only data dependency, faked in tests.
abstract class AccountRepository {
  Future<Account> fetch(int id);
}
