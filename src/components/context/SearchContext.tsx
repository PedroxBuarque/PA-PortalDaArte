import React, { createContext, useContext, useDeferredValue, useMemo, useState } from "react";

// Texto digitado na barra de pesquisa do Header.
//
// Fica num contexto (e não na URL) para que digitar não dispare navegação:
// o campo continua montado e com foco, e a lista de Descobrir apenas reage ao
// novo texto. Apagar o texto (query = "") restaura a lista completa.

type SearchContextValue = {
  query: string;
  setQuery: (value: string) => void;
};

const SearchContext = createContext<SearchContextValue>({
  query: "",
  setQuery: () => {},
});

export function SearchProvider({ children }: { children: React.ReactNode }) {
  const [query, setQuery] = useState("");
  const value = useMemo(() => ({ query, setQuery }), [query]);
  return <SearchContext.Provider value={value}>{children}</SearchContext.Provider>;
}

export const useSearch = () => useContext(SearchContext);

// ---------------------------------------------------------------------------
// Critério de busca ÚNICO, usado por todas as telas (Descobrir, Favoritos, Contratações, Mensagens
// e Carrinho). Assim o mesmo texto digitado no Header filtra do mesmo jeito em qualquer lugar.
// ---------------------------------------------------------------------------

/** trim + minúsculas, sem acentos, espaços repetidos viram um só. Aceita null/undefined/números. */
export const normalizeSearchText = (value: unknown): string =>
  String(value ?? "")
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .replace(/\s+/g, " ")
    .trim();

/** Palavras da pesquisa já normalizadas. Pesquisa vazia = lista vazia (ou seja, sem filtro). */
export const parseSearchTerms = (query: unknown): string[] =>
  normalizeSearchText(query).split(" ").filter(Boolean);

// Transforma qualquer campo (texto, número, lista, null) em texto pesquisável.
const toSearchable = (value: unknown, depth = 0): string => {
  if (value === null || value === undefined) return "";
  if (Array.isArray(value)) return depth > 2 ? "" : value.map((item) => toSearchable(item, depth + 1)).join(" ");
  if (typeof value === "object") return "";
  return String(value);
};

/**
 * true quando TODAS as palavras da pesquisa aparecem em algum dos campos (nome, estilo, instrumento,
 * serviço...). Sem palavras, tudo corresponde. Combina com os demais filtros da tela (use com &&).
 */
export const matchesSearch = (terms: string[], ...fields: unknown[]): boolean => {
  if (terms.length === 0) return true;
  const haystack = normalizeSearchText(fields.map((field) => toSearchable(field)).join(" "));
  return terms.every((term) => haystack.includes(term));
};

/**
 * Hook para as telas: devolve o texto digitado, as palavras normalizadas e uma função para limpar.
 * O filtro acompanha a digitação sem Enter (useDeferredValue mantém o campo fluido).
 */
export function useSearchTerms() {
  const { query, setQuery } = useSearch();
  const deferred = useDeferredValue(query);
  const terms = useMemo(() => parseSearchTerms(deferred), [deferred]);
  return { query, terms, hasQuery: terms.length > 0, clear: () => setQuery("") };
}
