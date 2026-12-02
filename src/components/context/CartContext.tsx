import AsyncStorage from '@react-native-async-storage/async-storage';
import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';

// "fixed": serviço de preço fixo, pode ser pago no checkout (o servidor revalida o valor).
// "quote": serviço com faixa de preço ou valor a combinar. Fica no carrinho para o cliente não perder o
//          serviço de vista, mas NÃO soma no total e NÃO vai para o pagamento: segue o fluxo de orçamento.
export type CartItemKind = 'fixed' | 'quote';

export type CartItem = {
  serviceId: number;
  artistId: number;
  artistName: string;
  serviceTitle: string;
  description?: string | null;
  price: number; // valor a pagar (itens "fixed"); 0 nos itens "quote"
  kind?: CartItemKind; // ausente = "fixed" (carrinhos salvos antes desta versão)
  priceMin?: number | null; // faixa informada pelo artista (itens "quote")
  priceMax?: number | null;
  modality?: string | null;
  imageUrl?: string | null;
};

/** Serviço como Descobrir e o Perfil público o conhecem (preços em R$ ou ausentes). */
export type CartableService = {
  id: number | string;
  title?: string | null;
  description?: string | null;
  priceMin?: number | string | null;
  priceMax?: number | string | null;
  modality?: string | null;
};

const asPrice = (value: unknown): number => {
  const number = Number(value);
  return Number.isFinite(number) && number > 0 ? number : 0;
};

/** ÚNICA regra de "preço fixo" no app: mínimo e máximo iguais e maiores que zero (máximo vazio = igual ao mínimo). */
export const fixedPriceOf = (service: Pick<CartableService, 'priceMin' | 'priceMax'>): number | null => {
  const low = asPrice(service.priceMin);
  const high = service.priceMax == null || service.priceMax === '' ? low : asPrice(service.priceMax);
  return low > 0 && high > 0 && Math.abs(low - high) < 0.005 ? low : null;
};

/**
 * Converte um serviço em item de carrinho. Qualquer serviço válido (id do serviço e do artista) é aceito:
 * preço fixo vira item pagável; faixa de preço ou "a combinar" vira item sob orçamento.
 * Devolve null só quando faltam dados essenciais (ids).
 */
export function toCartItem(
  service: CartableService,
  artist: { id: number | string; name?: string | null; imageUrl?: string | null },
): CartItem | null {
  const serviceId = Number(service?.id);
  const artistId = Number(artist?.id);
  if (!Number.isInteger(serviceId) || serviceId <= 0) return null;
  if (!Number.isInteger(artistId) || artistId <= 0) return null;
  const fixed = fixedPriceOf(service);
  return {
    serviceId,
    artistId,
    artistName: String(artist?.name || '').trim() || 'Artista',
    serviceTitle: String(service?.title || '').trim() || 'Serviço artístico',
    description: service?.description ? String(service.description) : null,
    price: fixed ?? 0,
    kind: fixed ? 'fixed' : 'quote',
    priceMin: asPrice(service.priceMin) || null,
    priceMax: asPrice(service.priceMax) || null,
    modality: service?.modality ? String(service.modality) : null,
    imageUrl: artist?.imageUrl ? String(artist.imageUrl) : null,
  };
}

export const isQuoteItem = (item: CartItem): boolean => item.kind === 'quote';

type CartContextValue = {
  items: CartItem[]; // todos os itens (pagáveis e sob orçamento)
  payableItems: CartItem[]; // só os de preço fixo: são os únicos enviados ao checkout
  quoteItems: CartItem[]; // sob orçamento
  count: number; // todos os itens
  payableCount: number;
  total: number; // soma apenas dos itens pagáveis
  hydrated: boolean;
  addItem: (item: CartItem) => 'added' | 'exists' | 'invalid';
  removeItem: (serviceId: number) => CartItem | null;
  restoreItem: (item: CartItem) => void;
  clearCart: () => void;
  clearPayable: () => void; // depois de um pagamento: remove os pagos e mantém os itens sob orçamento
  hasService: (serviceId: number) => boolean;
};

const STORAGE_KEY = 'portal_da_arte_cart_v1';
const CartContext = createContext<CartContextValue | null>(null);

const normalizeStoredItem = (raw: any): CartItem | null => {
  const serviceId = Number(raw?.serviceId);
  const artistId = Number(raw?.artistId);
  const price = Number(raw?.price);
  const kind: CartItemKind = raw?.kind === 'quote' ? 'quote' : 'fixed';
  if (!Number.isInteger(serviceId) || serviceId <= 0) return null;
  if (!Number.isInteger(artistId) || artistId <= 0) return null;
  // Item pagável precisa de preço; item sob orçamento não tem valor a pagar.
  if (kind === 'fixed' && (!Number.isFinite(price) || price <= 0)) return null;
  const serviceTitle = String(raw?.serviceTitle || '').trim();
  const artistName = String(raw?.artistName || '').trim();
  if (!serviceTitle || !artistName) return null;
  return {
    serviceId,
    artistId,
    price: kind === 'quote' ? 0 : price,
    kind,
    priceMin: asPrice(raw?.priceMin) || null,
    priceMax: asPrice(raw?.priceMax) || null,
    serviceTitle,
    artistName,
    description: typeof raw?.description === 'string' ? raw.description : null,
    modality: typeof raw?.modality === 'string' ? raw.modality : null,
    imageUrl: typeof raw?.imageUrl === 'string' ? raw.imageUrl : null,
  };
};

export function CartProvider({ children }: { children: React.ReactNode }) {
  const [items, setItems] = useState<CartItem[]>([]);
  const [hydrated, setHydrated] = useState(false);

  useEffect(() => {
    let active = true;
    (async () => {
      try {
        const raw = await AsyncStorage.getItem(STORAGE_KEY);
        if (!active || !raw) return;
        const parsed = JSON.parse(raw);
        if (!Array.isArray(parsed)) return;
        const valid = parsed.map(normalizeStoredItem).filter(Boolean) as CartItem[];
        const unique = Array.from(new Map(valid.map((item) => [item.serviceId, item])).values());
        if (active) setItems(unique);
      } catch (error) {
        console.warn('[Carrinho] Não foi possível restaurar o carrinho:', error);
      } finally {
        if (active) setHydrated(true);
      }
    })();
    return () => { active = false; };
  }, []);

  useEffect(() => {
    if (!hydrated) return;
    void AsyncStorage.setItem(STORAGE_KEY, JSON.stringify(items)).catch((error) => {
      console.warn('[Carrinho] Não foi possível salvar o carrinho:', error);
    });
  }, [items, hydrated]);

  const addItem = useCallback((item: CartItem): 'added' | 'exists' | 'invalid' => {
    // Dados inválidos são "invalid" (antes eram confundidos com "já está no carrinho").
    if (normalizeStoredItem(item) === null) return 'invalid';
    if (items.some((entry) => entry.serviceId === item.serviceId)) return 'exists';
    setItems((current) => current.some((entry) => entry.serviceId === item.serviceId) ? current : [...current, item]);
    return 'added';
  }, [items]);

  const removeItem = useCallback((serviceId: number): CartItem | null => {
    const removed = items.find((entry) => entry.serviceId === serviceId) || null;
    if (!removed) return null;
    setItems((current) => current.filter((entry) => entry.serviceId !== serviceId));
    return removed;
  }, [items]);

  const restoreItem = useCallback((item: CartItem) => {
    setItems((current) => current.some((entry) => entry.serviceId === item.serviceId) ? current : [...current, item]);
  }, []);

  const clearCart = useCallback(() => setItems([]), []);
  const clearPayable = useCallback(() => setItems((current) => current.filter(isQuoteItem)), []);
  const hasService = useCallback((serviceId: number) => items.some((entry) => entry.serviceId === serviceId), [items]);
  const payableItems = useMemo(() => items.filter((item) => !isQuoteItem(item)), [items]);
  const quoteItems = useMemo(() => items.filter(isQuoteItem), [items]);
  const total = useMemo(() => payableItems.reduce((sum, item) => sum + item.price, 0), [payableItems]);

  const value = useMemo<CartContextValue>(() => ({
    items,
    payableItems,
    quoteItems,
    count: items.length,
    payableCount: payableItems.length,
    total,
    hydrated,
    addItem,
    removeItem,
    restoreItem,
    clearCart,
    clearPayable,
    hasService,
  }), [items, payableItems, quoteItems, total, hydrated, addItem, removeItem, restoreItem, clearCart, clearPayable, hasService]);

  return <CartContext.Provider value={value}>{children}</CartContext.Provider>;
}

export function useCart() {
  const context = useContext(CartContext);
  if (!context) throw new Error('useCart deve ser usado dentro de CartProvider.');
  return context;
}
