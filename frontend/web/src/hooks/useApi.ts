import { useQuery, type UseQueryOptions } from "@tanstack/react-query";
import { apiRequest } from "../services/api";
import { useNativeAuth } from "../components/AuthProvider";

export function useApiQuery<T>(
  key: readonly unknown[],
  path: string,
  options: Omit<UseQueryOptions<T, Error>, "queryKey" | "queryFn"> = {},
) {
  const { getAccessTokenSilently, isAuthenticated } = useNativeAuth();
  const { enabled, ...queryOptions } = options;
  return useQuery<T, Error>({
    queryKey: key,
    queryFn: async () => {
      const token = await getAccessTokenSilently();
      return apiRequest<T>(path, token);
    },
    enabled: isAuthenticated && enabled !== false,
    ...queryOptions,
  });
}
