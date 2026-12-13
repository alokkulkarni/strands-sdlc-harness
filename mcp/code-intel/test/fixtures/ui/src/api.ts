export async function fetchAccount(id: number): Promise<{ owner: string }> {
  const res = await fetch(`/api/accounts/${id}`);
  return (await res.json()) as { owner: string };
}
