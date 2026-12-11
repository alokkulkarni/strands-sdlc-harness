import 'package:flutter/material.dart';

import 'account.dart';

class AccountScreen extends StatelessWidget {
  const AccountScreen({super.key, required this.repository, required this.accountId});

  final AccountRepository repository;
  final int accountId;

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('Account')),
      body: FutureBuilder<Account>(
        future: repository.fetch(accountId),
        builder: (context, snapshot) {
          if (snapshot.hasError) {
            return const Center(child: Text('We could not load this account.'));
          }
          final account = snapshot.data;
          if (account == null) {
            return const Center(child: CircularProgressIndicator(semanticsLabel: 'Loading account'));
          }
          return Padding(
            padding: const EdgeInsets.all(16),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(account.owner, style: Theme.of(context).textTheme.headlineSmall),
                const SizedBox(height: 8),
                Text('Balance: ${account.currency} ${account.balance}'),
              ],
            ),
          );
        },
      ),
    );
  }
}
