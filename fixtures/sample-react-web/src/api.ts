/** The account as sample-java-service returns it (GET /api/accounts/{id}). */
export interface Account {
  id: number;
  owner: string;
  balance: number;
  currency: string;
}

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

export async function fetchAccount(id: number): Promise<Account> {
  const res = await fetch(`/api/accounts/${id}`);
  if (!res.ok) throw new ApiError(res.status, `could not load account ${id}`);
  return (await res.json()) as Account;
}
