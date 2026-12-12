import 'package:flutter/material.dart';

import 'account.dart';
import 'account_screen.dart';

void main() {
  runApp(const AccountsApp(repository: _DemoRepository()));
}

class AccountsApp extends StatelessWidget {
  const AccountsApp({super.key, required this.repository});

  final AccountRepository repository;

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'Accounts',
      theme: ThemeData(colorSchemeSeed: const Color(0xFF0B57D0)),
      home: AccountScreen(repository: repository, accountId: 1),
    );
  }
}

/// Demo data until the app calls sample-java-service (no network code in the fixture yet).
class _DemoRepository implements AccountRepository {
  const _DemoRepository();

  @override
  Future<Account> fetch(int id) async =>
      Account(id: id, owner: 'Ada Lovelace', balance: '1250.50', currency: 'GBP');
}
