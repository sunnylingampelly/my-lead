/** Booking pages (appointment scheduling) API calls and query hooks. */
import { useQuery } from '@tanstack/react-query'
import { http } from './client'
import type { Booking, BookingFilters, BookingMeta, BookingPage, BookingPageUpdate, BookingStatus } from '@/types/booking'

const data = <T>(p: Promise<{ data: T }>) => p.then((r) => r.data)
const clean = (o: object) => Object.fromEntries(Object.entries(o).filter(([, v]) => v !== undefined && v !== '' && v !== null))

export const bookingApi = (appId: string) => {
  const b = `/apps/${appId}/bookings`
  return {
    pages: () => data(http.get<BookingPage[]>(`${b}/pages`)),
    meta: () => data(http.get<BookingMeta>(`${b}/meta`)),
    page: (id: string) => data(http.get<BookingPage>(`${b}/pages/${id}`)),
    create: (name: string) => data(http.post<BookingPage>(`${b}/pages`, { name })),
    update: (id: string, body: BookingPageUpdate) => data(http.patch<BookingPage>(`${b}/pages/${id}`, body)),
    remove: (id: string) => data(http.delete(`${b}/pages/${id}`)),
    bookings: (f: BookingFilters) => data(http.get<Booking[]>(b, { params: clean(f) })),
    booking: (id: string) => data(http.get<Booking>(`${b}/${id}`)),
    /** Email the guest that you're running `minutes` late (5, 10, 15, 20 or 30). */
    runningLate: (id: string, minutes: number) => data(http.post<Booking>(`${b}/${id}/running-late`, { minutes })),
    setStatus: (id: string, body: { status: Exclude<BookingStatus, 'rescheduled'>; reason?: string; notify_visitor?: boolean }) =>
      data(http.post<Booking>(`${b}/${id}/status`, body)),
  }
}

export const bkk = {
  all: (appId: string) => ['bookings', appId] as const,
  pages: (appId: string) => ['bookings', appId, 'pages'] as const,
  meta: (appId: string) => ['bookings', appId, 'meta'] as const,
  page: (appId: string, id: string) => ['bookings', appId, 'page', id] as const,
  list: (appId: string, f: BookingFilters) => ['bookings', appId, 'list', f] as const,
  one: (appId: string, id: string) => ['bookings', appId, 'one', id] as const,
}

export const useBookingPages = (appId: string, enabled = true) => useQuery({ queryKey: bkk.pages(appId), queryFn: () => bookingApi(appId).pages(), enabled })
export const useBookingMeta = (appId: string) => useQuery({ queryKey: bkk.meta(appId), queryFn: () => bookingApi(appId).meta(), staleTime: 60_000 })
export const useBookingPage = (appId: string, id: string) => useQuery({ queryKey: bkk.page(appId, id), queryFn: () => bookingApi(appId).page(id) })
export const useBookings = (appId: string, f: BookingFilters) => useQuery({ queryKey: bkk.list(appId, f), queryFn: () => bookingApi(appId).bookings(f) })
export const useBooking = (appId: string, id: string | null) =>
  useQuery({ queryKey: bkk.one(appId, id ?? ''), queryFn: () => bookingApi(appId).booking(id!), enabled: !!id })
