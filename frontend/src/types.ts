// User Roles
export type UserRole = 'FARMER' | 'VENDOR' | 'ADMIN';

export interface User {
  id: number;
  name: string;
  email: string;
  phone: string;
  role: UserRole;
  is_equipment_owner: boolean;
  location: string;
  created_at: string;
  updated_at?: string;
}

export interface AuthResponse {
  access_token: string;
  token_type: string;
  user: User;
}

// Product Categories
export type ProductCategory = 'SEEDS' | 'FERTILIZER' | 'PESTICIDE' | 'IRRIGATION' | 'SPRAYER';

export interface Product {
  id: number;
  product_id?: string;
  vendor_id: number;
  name: string;
  category: ProductCategory;
  price: number;
  stock: number;
  description: string;
  image_url: string;
  vendor_name?: string;
  availability_status?: 'IN_STOCK' | 'LOW_STOCK' | 'OUT_OF_STOCK';
  created_at: string;
  updated_at?: string;
}

// Cart Item
export interface CartItem {
  id: number;
  farmer_id: number;
  product_id: number;
  quantity: number;
  product?: Product;
}

// Order Statuses
export type OrderStatus = 'PLACED' | 'CONFIRMED' | 'SHIPPED' | 'DELIVERED' | 'CANCELLED';

export interface OrderItem {
  id: number;
  order_id: number;
  product_id: number;
  quantity: number;
  price_at_purchase: number;
  product?: Product;
}

export interface Order {
  id: number;
  farmer_id: number;
  farmer_name?: string;
  status: OrderStatus;
  total_amount: number;
  delivery_address?: string;
  razorpay_order_id?: string;
  razorpay_payment_id?: string;
  items: OrderItem[];
  created_at: string;
  updated_at?: string;
}

// Equipment Types & Rate Units
export type EquipmentType = 
  | 'TRACTOR' 
  | 'ROTAVATOR' 
  | 'HARVESTER' 
  | 'CULTIVATOR' 
  | 'SEED_DRILL' 
  | 'SPRAYER'
  | 'PLOUGH_LEVELER';

export type RateUnit = 'HOUR' | 'DAY';

export interface Equipment {
  id: number;
  rental_id?: string;
  product_id?: string;
  owner_id: number;
  owner_name?: string;
  owner_phone?: string;
  type: EquipmentType;
  name: string;
  description: string;
  specifications: string;
  rate: number;
  rate_unit: RateUnit;
  location: string;
  image_url: string;
  stock_quantity?: number;
  availability_status?: 'AVAILABLE' | 'HIGH_DEMAND' | 'MAINTENANCE';
  created_at: string;
  updated_at?: string;
}

export interface AvailabilitySlot {
  id: number;
  equipment_id: number;
  start_date: string;
  end_date: string;
  is_booked: boolean;
}

// Booking Statuses
export type BookingStatus = 
  | 'QUEUED' 
  | 'CONFIRMATION_PENDING' 
  | 'CONFIRMED' 
  | 'ACTIVE' 
  | 'COMPLETED' 
  | 'EXPIRED' 
  | 'CANCELLED';

export interface BookingRequest {
  start_time?: string | null;
  end_time?: string | null;
  id: number;
  equipment_id: number;
  equipment_name?: string;
  equipment_type?: EquipmentType;
  equipment_rate?: number;
  equipment_rate_unit?: RateUnit;
  equipment_location?: string;
  farmer_id: number;
  farmer_name?: string;
  farmer_phone?: string;
  start_date: string;
  end_date: string;
  status: BookingStatus;
  queue_position: number;
  confirmation_deadline?: string;
  created_at: string;
  updated_at?: string;
}

// Payment
export type PaymentStatus = 'SUCCESS' | 'FAILED' | 'PENDING';

export interface Payment {
  id: number;
  user_id: number;
  order_id?: number;
  razorpay_order_id: string;
  razorpay_payment_id: string;
  amount: number;
  status: PaymentStatus;
  created_at: string;
}

// Admin Stats
export interface AdminStats {
  total_users: number;
  total_farmers: number;
  total_vendors: number;
  total_equipment_owners: number;
  total_products: number;
  total_equipment: number;
  total_orders: number;
  total_bookings: number;
  pending_rental_requests: number;
  active_queue_entries: number;
  completed_rentals: number;
  total_revenue: number;
}

// ====================================================================
// SEMESTER PROJECT: 4-TABLE RENTAL MODULE TYPES
// ====================================================================

export interface EquipmentListing {
  listing_id: number;
  owner_id: number;
  owner_name?: string;
  owner_phone?: string;
  equipment_name: string;
  category: string;
  description?: string;
  specifications?: string;
  price_per_day: number;
  rate_unit?: RateUnit;
  total_quantity: number;
  available_quantity?: number;
  location?: string;
  listing_status: 'active' | 'deactivated' | 'inactive';
  image_url?: string;
  rental_id?: string;
  created_at: string;
  updated_at?: string;
}

export interface RentalRecord {
  rental_id: number;
  listing_id: number;
  farmer_id: number;
  farmer_name?: string;
  farmer_phone?: string;
  equipment_name?: string;
  location?: string;
  quantity_rented: number;
  rental_start_date: string;
  rental_end_date: string;
  rental_start_time?: string | null;
  rental_end_time?: string | null;
  rate_unit?: RateUnit;
  rental_status: 'pending' | 'approved' | 'active' | 'completed' | 'cancelled' | 'rejected';
  total_amount: number;
  created_at: string;
  updated_at?: string;
}

export interface RentalPayment {
  payment_id: number;
  rental_id: number;
  amount: number;
  payment_method: string;
  payment_status: 'pending' | 'successful' | 'failed' | 'refunded';
  transaction_reference?: string;
  payment_date?: string;
  created_at: string;
}

export interface RentalQueueEntry {
  queue_id: number;
  listing_id: number;
  farmer_id: number;
  farmer_name?: string;
  equipment_name?: string;
  requested_quantity: number;
  requested_start_date: string;
  requested_end_date: string;
  requested_start_time?: string | null;
  requested_end_time?: string | null;
  rate_unit?: RateUnit;
  queue_position: number;
  queue_status: 'waiting' | 'notified' | 'claimed' | 'fulfilled' | 'cancelled';
  created_at: string;
}

export interface AdminRentalRecord extends RentalRecord {
  owner_id: number;
  owner_name: string;
  owner_phone?: string;
  equipment_reference?: string;
  paid_amount: number;
  can_cancel: boolean;
}

export interface AdminRentalQueueEntry extends RentalQueueEntry {
  owner_id: number;
  owner_name: string;
  owner_phone?: string;
  equipment_reference?: string;
  farmer_phone?: string;
  location?: string;
}

export interface AdminRentalActivity {
  rentals: AdminRentalRecord[];
  queue: AdminRentalQueueEntry[];
  legacy_bookings: BookingRequest[];
}

export interface AvailabilityCheck {
  listing_id: number;
  total_quantity: number;
  booked_quantity: number;
  available_quantity: number;
  start_date: string;
  end_date: string;
}

export interface Notification {
  id: number;
  user_id: number;
  title: string;
  message: string;
  type: string;
  link?: string;
  is_read: boolean;
  created_at: string;
}

export interface FarmerDashboardStats {
  active_rentals_count: number;
  completed_rentals_count: number;
  waiting_queue_count: number;
  notified_queue_count: number;
  total_orders_count: number;
  total_rental_spent: number;
  total_marketplace_spent: number;
}

export interface OwnerDashboardStats {
  total_listings_count: number;
  pending_requests_count: number;
  active_rentals_count: number;
  completed_rentals_count: number;
  total_rental_earnings: number;
  waiting_queue_count: number;
}
