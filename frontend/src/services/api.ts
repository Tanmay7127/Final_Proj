import axios from 'axios';
import {
  User,
  Product,
  CartItem,
  Order,
  OrderItem,
  Equipment,
  AvailabilitySlot,
  BookingRequest,
  AdminStats,
  AdminRentalActivity,
  OrderStatus,
  EquipmentListing,
  RentalRecord,
  RentalPayment,
  RentalQueueEntry,
  AvailabilityCheck,
  Notification,
  FarmerDashboardStats,
  OwnerDashboardStats,
} from '../types';

const API_BASE = (import.meta.env.VITE_API_URL || '').replace(/\/$/, '');

export const apiClient = axios.create({
  baseURL: `${API_BASE}/api`,
  headers: {
    'Content-Type': 'application/json',
  },
  timeout: 30000,
});

// Attach token to outgoing requests
apiClient.interceptors.request.use((config) => {
  const token = sessionStorage.getItem('krishi_token');
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

function normalizeImages(value: any): any {
  if (Array.isArray(value)) return value.map(normalizeImages);
  if (value && typeof value === 'object') {
    for (const [key, item] of Object.entries(value)) {
      value[key] = key === 'image_url' && typeof item === 'string' ? item.replace('/src/assets/', '/assets/') : normalizeImages(item);
    }
  }
  return value;
}
apiClient.interceptors.response.use(response => { normalizeImages(response.data); return response; }, (error) => {
  const detail = error.response?.data?.detail;
  if (Array.isArray(detail)) {
    error.response.data.detail = detail.map((issue: any) => issue.msg).join('; ');
  }
  return Promise.reject(error);
});

// All rental screens use the same listing IDs and billing units as rental records.
function asEquipment(row: EquipmentListing): Equipment {
  return {
    id: row.listing_id, rental_id: row.rental_id, owner_id: row.owner_id,
    owner_name: row.owner_name, owner_phone: row.owner_phone,
    type: row.category as Equipment['type'], name: row.equipment_name,
    description: row.description || '', specifications: row.specifications || '',
    rate: Number(row.price_per_day), rate_unit: row.rate_unit || 'DAY', location: row.location || '',
    stock_quantity: row.total_quantity, availability_status: row.listing_status === 'active' ? 'AVAILABLE' : 'MAINTENANCE',
    image_url: (row.image_url || '').replace('/src/assets/', '/assets/'),
    created_at: row.created_at, updated_at: row.updated_at,
  };
}
function listingPayload(data: any) {
  return { equipment_name: data.name, category: data.type, description: data.description,
    specifications: data.specifications, price_per_day: data.rate, rate_unit: data.rate_unit,
    total_quantity: data.stock_quantity, location: data.location,
    image_url: data.image_url, rental_id: data.rental_id };
}

export const api = {
  async checkBackendHealth(): Promise<boolean> {
    try { return (await apiClient.get('/health', { timeout: 5000 })).status === 200; }
    catch { return false; }
  },
  async login(email: string, password?: string) { return (await apiClient.post('/auth/login', {email, password})).data; },
  async register(data: {name: string; email: string; password?: string; phone: string; role: 'FARMER' | 'VENDOR' | 'ADMIN'; is_equipment_owner?: boolean; location: string}) { return (await apiClient.post('/auth/register', data)).data; },
  async forgotPassword(email: string) { return (await apiClient.post('/auth/forgot-password', {email})).data; },
  async resetPassword(token: string, new_password: string) { return (await apiClient.post('/auth/reset-password', {token, new_password})).data; },
  async getMe(): Promise<User> { return (await apiClient.get('/auth/me')).data; },
  async updateProfile(data: Partial<User> & {password?: string; current_password?: string}): Promise<User> { return (await apiClient.put('/auth/me', data)).data; },
  async getProducts(category?: string, search?: string): Promise<Product[]> { return (await apiClient.get('/products', {params: {category, search}})).data; },
  async getProduct(id: number): Promise<Product> { return (await apiClient.get(`/products/${id}`)).data; },
  async createProduct(data: any): Promise<Product> { return (await apiClient.post('/products', data)).data; },
  async updateProduct(id: number, data: any): Promise<Product> { return (await apiClient.put(`/products/${id}`, data)).data; },
  async deleteProduct(id: number): Promise<boolean> { await apiClient.delete(`/products/${id}`); return true; },
  async getMyVendorProducts(): Promise<Product[]> { return (await apiClient.get('/products/my')).data; },
  async getCart(): Promise<CartItem[]> { return (await apiClient.get('/cart')).data; },
  async addToCart(product_id: number, quantity=1): Promise<CartItem> { return (await apiClient.post('/cart', {product_id, quantity})).data; },
  async updateCartItem(id: number, quantity: number): Promise<CartItem> { return (await apiClient.put(`/cart/${id}`, {quantity})).data; },
  async deleteCartItem(id: number): Promise<boolean> { await apiClient.delete(`/cart/${id}`); return true; },
  async clearCart(): Promise<boolean> { await apiClient.delete('/cart'); return true; },
  async createRazorpayOrder(order_id: number) { return (await apiClient.post('/payments/create-order', {order_id})).data; },
  async createOrder(payload: any): Promise<Order> { return (await apiClient.post('/orders', payload)).data; },
  async verifyPayment(data: {order_id: number; razorpay_order_id: string; razorpay_payment_id: string; razorpay_signature: string}): Promise<boolean> { await apiClient.post('/payments/verify', data); return true; },
  async getMyOrders(): Promise<Order[]> { return (await apiClient.get('/orders/my')).data; },
  async getOrder(id: number): Promise<Order> { return (await apiClient.get(`/orders/${id}`)).data; },
  async updateOrderStatus(id: number, status: OrderStatus): Promise<Order> { return (await apiClient.put(`/orders/${id}/status`, {status})).data; },
  async getEquipment(type?: string, location?: string, search?: string, maxPrice?: number): Promise<Equipment[]> {
    const rows: EquipmentListing[] = (await apiClient.get('/rentals/listings', {params: {category: type, location, search, max_price: maxPrice}})).data;
    return rows.map(asEquipment);
  },
  async getEquipmentById(id: number): Promise<Equipment> { return asEquipment((await apiClient.get(`/rentals/listings/${id}`)).data); },
  async createEquipment(data: any): Promise<Equipment> { return asEquipment((await apiClient.post('/rentals/listings', listingPayload(data))).data); },
  async updateEquipment(id: number, data: any): Promise<Equipment> { return asEquipment((await apiClient.put(`/rentals/listings/${id}`, listingPayload(data))).data); },
  async deleteEquipment(id: number): Promise<boolean> { await apiClient.delete(`/rentals/listings/${id}`); return true; },
  async getMyListedEquipment(): Promise<Equipment[]> { return ((await apiClient.get('/rentals/my-listings')).data as EquipmentListing[]).map(asEquipment); },
  async getEquipmentBookings(id: number): Promise<BookingRequest[]> { return (await apiClient.get(`/rentals/listings/${id}/schedule`)).data; },
  async createBooking(data: {equipment_id: number; start_date: string; end_date: string}): Promise<BookingRequest> { return (await apiClient.post('/bookings', data)).data; },
  async getMyBookings(): Promise<BookingRequest[]> { return (await apiClient.get('/bookings/my')).data; },
  async getOwnerBookings(): Promise<BookingRequest[]> { return (await apiClient.get('/bookings/owner')).data; },
  async getBooking(id: number): Promise<BookingRequest> { return (await apiClient.get(`/bookings/${id}`)).data; },
  async confirmBooking(id: number): Promise<BookingRequest> { return (await apiClient.post(`/bookings/${id}/confirm`)).data; },
  async cancelBooking(id: number): Promise<BookingRequest> { return (await apiClient.post(`/bookings/${id}/cancel`)).data; },
  async getAdminStats(): Promise<AdminStats> { return (await apiClient.get('/admin/stats')).data; },
  async getAllUsers(): Promise<User[]> { return (await apiClient.get('/admin/users')).data; },
  async getAdminUsers(): Promise<User[]> { return this.getAllUsers(); },
  async getAdminOrders(): Promise<Order[]> { return this.getAllOrders(); },
  async getAllOrders(): Promise<Order[]> { return (await apiClient.get('/admin/orders')).data; },
  async getAdminRentalActivity(): Promise<AdminRentalActivity> { return (await apiClient.get('/admin/rental-activity')).data; },
  async getAllBookings(): Promise<BookingRequest[]> { return (await apiClient.get('/admin/bookings')).data; },
  async createRentalGatewayOrder(rentalId: number) { return (await apiClient.post(`/rentals/records/${rentalId}/payment-order`)).data; },
  async verifyRentalPayment(rentalId: number, data: {razorpay_order_id: string; razorpay_payment_id: string; razorpay_signature: string}): Promise<RentalPayment> { return (await apiClient.post(`/rentals/records/${rentalId}/verify-payment`, data)).data; },

  // Table 1: Equipment Listings
  async getEquipmentListings(params?: {
    category?: string;
    location?: string;
    search?: string;
    start_date?: string;
    end_date?: string;
  }): Promise<EquipmentListing[]> {
    const res = await apiClient.get('/rentals/listings', { params });
    return res.data;
  },

  async getEquipmentListingDetail(id: number, startDate?: string, endDate?: string): Promise<EquipmentListing> {
    const params = (startDate && endDate) ? { start_date: startDate, end_date: endDate } : undefined;
    const res = await apiClient.get(`/rentals/listings/${id}`, { params });
    return res.data;
  },

  async createEquipmentListing(data: Partial<EquipmentListing>): Promise<EquipmentListing> {
    const res = await apiClient.post('/rentals/listings', data);
    return res.data;
  },

  async updateEquipmentListing(id: number, data: Partial<EquipmentListing>): Promise<EquipmentListing> {
    const res = await apiClient.put(`/rentals/listings/${id}`, data);
    return res.data;
  },

  async deleteEquipmentListing(id: number): Promise<{ status: string; message: string }> {
    const res = await apiClient.delete(`/rentals/listings/${id}`);
    return res.data;
  },

  async getMyEquipmentListings(): Promise<EquipmentListing[]> {
    const res = await apiClient.get('/rentals/my-listings');
    return res.data;
  },

  // Dynamic Availability
  async checkEquipmentAvailability(listingId: number, startDate: string, endDate: string, startTime?: string, endTime?: string): Promise<AvailabilityCheck> {
    const res = await apiClient.get(`/rentals/listings/${listingId}/availability`, {
      params: { start_date: startDate, end_date: endDate, start_time: startTime, end_time: endTime }
    });
    return res.data;
  },

  // Table 2: Rental Records
  async requestRental(data: {
    listing_id: number;
    quantity_rented: number;
    rental_start_date: string;
    rental_end_date: string;
    rental_start_time?: string;
    rental_end_time?: string;
  }): Promise<RentalRecord> {
    const res = await apiClient.post('/rentals/records', data);
    return res.data;
  },

  async getMyRentals(): Promise<RentalRecord[]> {
    const res = await apiClient.get('/rentals/my-rentals');
    return res.data;
  },

  async getOwnerRentalRequests(): Promise<RentalRecord[]> {
    const res = await apiClient.get('/rentals/owner-requests');
    return res.data;
  },

  async updateRentalStatus(rentalId: number, status: string): Promise<RentalRecord> {
    const res = await apiClient.patch(`/rentals/records/${rentalId}/status`, {
      rental_status: status
    });
    return res.data;
  },

  // Table 3: Rental Payments
  async createRentalPayment(data: {
    rental_id: number;
    amount: number;
    payment_method?: string;
    payment_status?: string;
    transaction_reference?: string;
  }): Promise<RentalPayment> {
    const res = await apiClient.post('/rentals/payments', data);
    return res.data;
  },

  async getRentalPayments(rentalId: number): Promise<RentalPayment[]> {
    const res = await apiClient.get(`/rentals/records/${rentalId}/payments`);
    return res.data;
  },

  // Table 4: Rental Queue
  async joinRentalQueue(data: {
    listing_id: number;
    requested_quantity: number;
    requested_start_date: string;
    requested_end_date: string;
    requested_start_time?: string;
    requested_end_time?: string;
  }): Promise<RentalQueueEntry> {
    const res = await apiClient.post('/rentals/queue', data);
    return res.data;
  },

  async getMyQueueEntries(): Promise<RentalQueueEntry[]> {
    const res = await apiClient.get('/rentals/my-queue');
    return res.data;
  },

  async leaveRentalQueue(queueId: number): Promise<{ status: string; message: string }> {
    const res = await apiClient.delete(`/rentals/queue/${queueId}`);
    return res.data;
  },

  async getListingQueue(listingId: number): Promise<RentalQueueEntry[]> {
    const res = await apiClient.get(`/rentals/listings/${listingId}/queue`);
    return res.data;
  },

  // In-App Notifications
  async getNotifications(limit: number = 50): Promise<Notification[]> {
    const res = await apiClient.get('/notifications', { params: { limit } });
    return res.data;
  },

  async getUnreadNotificationCount(): Promise<{ unread_count: number }> {
    const res = await apiClient.get('/notifications/unread-count');
    return res.data;
  },

  async markNotificationRead(id: number): Promise<Notification> {
    const res = await apiClient.patch(`/notifications/${id}/read`);
    return res.data;
  },

  async markAllNotificationsRead(): Promise<{ status: string; message: string }> {
    const res = await apiClient.patch('/notifications/read-all');
    return res.data;
  },

  // Actual Database Dashboard Statistics
  async getFarmerDashboardStats(): Promise<FarmerDashboardStats> {
    const res = await apiClient.get('/rentals/dashboard/farmer');
    return res.data;
  },

  async getOwnerDashboardStats(): Promise<OwnerDashboardStats> {
    const res = await apiClient.get('/rentals/dashboard/owner');
    return res.data;
  },
};
