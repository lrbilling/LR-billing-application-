import {
  DEFAULT_BOOKING_SOURCES,
  type AppSettings,
  type Bill,
  type Booking,
  type ExtraCharge,
  type Guest,
  type Room,
  type RoomType,
  type User,
} from '../types';
import { env } from '../config/env';
import { computeBillAmounts, formatInvoiceNumber, getFinancialYear } from '../utils/billing';
import { roundMoney } from '../utils/currency';
import { addDaysISO, calculateNights, getTodayISO } from '../utils/dates';

export interface MockDatabase {
  users: (User & { password: string })[];
  rooms: Omit<Room, 'status'>[];
  guests: Guest[];
  bookings: Booking[];
  bills: Bill[];
  settings: AppSettings;
  invoiceSeqByFY: Record<string, number>;
  usedInvoiceNumbers: string[];
  bookingSeq: number;
}

export function createSeedDatabase(): MockDatabase {
  const today = getTodayISO();
  const currentFY = getFinancialYear(today);
  const nowISO = new Date().toISOString();

  const users: (User & { password: string })[] = [
    {
      id: 'user-admin',
      username: 'admin',
      password: 'password123',
      name: 'Rajesh Sharma',
      role: 'admin',
    },
    {
      id: 'user-staff',
      username: 'staff',
      password: 'password123',
      name: 'Priya Nair',
      role: 'staff',
    },
  ];

  const rooms: Omit<Room, 'status'>[] = [
    // Ground floor (4) — all 2 Bedroom (₹2,000 standard)
    { id: 'room-1001', number: '1001', type: '2 Bedroom', pricePerNight: 2000, floor: 'Ground floor' },
    { id: 'room-1002', number: '1002', type: '2 Bedroom', pricePerNight: 2000, floor: 'Ground floor' },
    { id: 'room-1003', number: '1003', type: '2 Bedroom', pricePerNight: 2000, floor: 'Ground floor' },
    { id: 'room-1004', number: '1004', type: '2 Bedroom', pricePerNight: 2000, floor: 'Ground floor' },
    // First floor (6) — 1101 is 3 Bedroom (₹2,700); 1102–1106 are 2 Bedroom (₹2,000)
    { id: 'room-1101', number: '1101', type: '3 Bedroom', pricePerNight: 2700, floor: 'First floor' },
    { id: 'room-1102', number: '1102', type: '2 Bedroom', pricePerNight: 2000, floor: 'First floor' },
    { id: 'room-1103', number: '1103', type: '2 Bedroom', pricePerNight: 2000, floor: 'First floor' },
    { id: 'room-1104', number: '1104', type: '2 Bedroom', pricePerNight: 2000, floor: 'First floor' },
    { id: 'room-1105', number: '1105', type: '2 Bedroom', pricePerNight: 2000, floor: 'First floor' },
    { id: 'room-1106', number: '1106', type: '2 Bedroom', pricePerNight: 2000, floor: 'First floor' },
    // Second floor (6) — 1201 is 3 Bedroom (₹2,700); 1202–1206 are 2 Bedroom (₹2,000)
    { id: 'room-1201', number: '1201', type: '3 Bedroom', pricePerNight: 2700, floor: 'Second floor' },
    { id: 'room-1202', number: '1202', type: '2 Bedroom', pricePerNight: 2000, floor: 'Second floor' },
    { id: 'room-1203', number: '1203', type: '2 Bedroom', pricePerNight: 2000, floor: 'Second floor' },
    { id: 'room-1204', number: '1204', type: '2 Bedroom', pricePerNight: 2000, floor: 'Second floor' },
    { id: 'room-1205', number: '1205', type: '2 Bedroom', pricePerNight: 2000, floor: 'Second floor' },
    { id: 'room-1206', number: '1206', type: '2 Bedroom', pricePerNight: 2000, floor: 'Second floor' },
  ];

  const guests: Guest[] = [
    {
      id: 'guest-sample',
      name: 'JAYALAKSHMI',
      phone: '9840011223',
      address: 'Kanchipuram, Tamil Nadu',
      createdAt: addDaysISO(today, -10),
    },
    {
      id: 'guest-1',
      name: 'Arjun Mehta',
      phone: '9876543210',
      address: '14 MG Road, Bengaluru, Karnataka',
      createdAt: addDaysISO(today, -15),
    },
    {
      id: 'guest-2',
      name: 'Sneha Kulkarni',
      phone: '9820112233',
      address: '22 FC Road, Pune, Maharashtra',
      createdAt: addDaysISO(today, -10),
    },
    {
      id: 'guest-3',
      name: 'Vikram Reddy',
      phone: '9949012345',
      address: 'Banjara Hills, Hyderabad, Telangana',
      createdAt: addDaysISO(today, -8),
    },
    {
      id: 'guest-4',
      name: 'Ananya Iyer',
      phone: '9840098765',
      address: 'Adyar, Chennai, Tamil Nadu',
      createdAt: addDaysISO(today, -4),
    },
    {
      id: 'guest-5',
      name: 'Rohan Desai',
      phone: '9898123456',
      address: 'Navrangpura, Ahmedabad, Gujarat',
      createdAt: addDaysISO(today, -2),
    },
  ];

  const settings: AppSettings = {
    hotelName: 'L. R RESIDENCY',
    tagline: 'WHERE COMFORT MEETS HOSPITALITY',
    hotelPan: 'CDZPJ4834M',
    hotelGstin: '33CDZPJ4834M1ZT',
    hotelPhone: '9445111360',
    hotelEmail: 'residency.lr@gmail.com',
    hotelAddress: '7ab, C. N. Annadurai Street, Kanchipuram., Kanchipuram, Tamil Nadu, 631502',
    placeOfSupply: 'Tamil Nadu',
    logoUrl: './assets/logo-placeholder.svg',
    signatureUrl: './assets/signature-placeholder.svg',
    invoiceTerms: [
      'Any damages caused by the guest to our property will be charged accordingly.',
      'Any stains in our cloths(such as bed sheet, blankets, pillow cover, etc., will be charged accordingly.',
      'Guests are requested to look after their valuable things carefully.',
    ],
    bookingSources: [...DEFAULT_BOOKING_SOURCES],
    defaultTaxRate: env.defaultTaxRate,
  };

  const mkBooking = (params: {
    id: string;
    code: string;
    room: Omit<Room, 'status'>;
    guest: Guest;
    checkIn: string;
    checkOut: string;
    status: Booking['status'];
    idChecked: boolean;
    notes?: string;
    bookedThrough?: string;
    numPersons?: number;
    gender?: Booking['gender'];
  }): Booking => ({
    id: params.id,
    bookingCode: params.code,
    bookingDate: params.checkIn,
    bookingMode: 'walk_in',
    roomId: params.room.id,
    roomIds: [params.room.id],
    roomNumber: params.room.number,
    roomNumbers: [params.room.number],
    roomType: params.room.type as RoomType,
    numRooms: 1,
    agreedTotal: params.room.pricePerNight * Math.max(1, calculateNights(params.checkIn, params.checkOut)),
    advanceTotal: 0,
    refundTotal: 0,
    netAdvance: 0,
    agreedBalance: params.room.pricePerNight * Math.max(1, calculateNights(params.checkIn, params.checkOut)),
    payments: [],
    guestId: params.guest.id,
    guestName: params.guest.name,
    guestPhone: params.guest.phone,
    guestAddress: params.guest.address,
    gender: params.gender ?? 'not_specified',
    numPersons: params.numPersons ?? 2,
    idChecked: params.idChecked,
    checkInDate: params.checkIn,
    checkInTime: '12:00',
    checkOutDate: params.checkOut,
    checkOutTime: '11:00',
    numDays: Math.max(1, calculateNights(params.checkIn, params.checkOut)),
    bookedThrough: params.bookedThrough ?? 'Walk-in',
    bookingType: 'billing',
    pricePerNight: params.room.pricePerNight,
    status: params.status,
    notes: params.notes,
    createdAt: nowISO,
    updatedAt: nowISO,
  });

  const bookings: Booking[] = [
    // Sample checked-out booking on Room 1203 (2 Bedroom)
    mkBooking({
      id: 'bk-1001',
      code: 'BK-1001',
      room: rooms[12], // 1203 (2 Bedroom)
      guest: guests[0],
      checkIn: addDaysISO(today, -1),
      checkOut: today,
      status: 'checked_out',
      idChecked: true,
      notes: 'Sample tax invoice booking',
    }),
    // Today's check-out (Room 1003, 2 Bedroom)
    mkBooking({
      id: 'bk-1002',
      code: 'BK-1002',
      room: rooms[2], // 1003
      guest: guests[1],
      checkIn: addDaysISO(today, -2),
      checkOut: today,
      status: 'checked_in',
      idChecked: true,
      notes: 'Late morning departure',
    }),
    // Currently occupied (Room 1102, 2 Bedroom)
    mkBooking({
      id: 'bk-1003',
      code: 'BK-1003',
      room: rooms[5], // 1102
      guest: guests[2],
      checkIn: addDaysISO(today, -1),
      checkOut: addDaysISO(today, 2),
      status: 'checked_in',
      idChecked: true,
      notes: 'Corporate stay',
    }),
    // Currently occupied 3 Bedroom (Room 1101)
    mkBooking({
      id: 'bk-1004',
      code: 'BK-1004',
      room: rooms[4], // 1101
      guest: guests[3],
      checkIn: addDaysISO(today, -1),
      checkOut: addDaysISO(today, 3),
      status: 'checked_in',
      idChecked: true,
    }),
    // Today's check-in (same-day turnaround on Room 1003)
    mkBooking({
      id: 'bk-1005',
      code: 'BK-1005',
      room: rooms[2], // 1003
      guest: guests[4],
      checkIn: today,
      checkOut: addDaysISO(today, 2),
      status: 'reserved',
      idChecked: false,
      notes: 'Arriving around 2:00 PM',
    }),
    // Today's check-in on Room 1001
    mkBooking({
      id: 'bk-1006',
      code: 'BK-1006',
      room: rooms[0], // 101
      guest: guests[5], // Rohan Desai
      checkIn: today,
      checkOut: addDaysISO(today, 1),
      status: 'reserved',
      idChecked: false,
      notes: 'Requested quiet room',
    }),
    // Returning guest Arjun Mehta (upcoming) — demonstrates Previous Balance from bk-1002
    mkBooking({
      id: 'bk-1007',
      code: 'BK-1007',
      room: rooms[8], // 302
      guest: guests[1], // Arjun Mehta
      checkIn: addDaysISO(today, 3),
      checkOut: addDaysISO(today, 5),
      status: 'reserved',
      idChecked: false,
      notes: 'Family weekend visit',
    }),
  ];

  const defaultTax = env.defaultTaxRate;
  const usedInvoiceNumbers: string[] = [];

  const mkBill = (
    booking: Booking,
    seq: number,
    invoiceDate: string,
    extraCharges: ExtraCharge[],
    discount: number,
    taxRate: number,
    paymentStatus: Bill['paymentStatus'],
  ): Bill => {
    const invoiceNumber = formatInvoiceNumber(currentFY, seq);
    usedInvoiceNumbers.push(invoiceNumber);

    const nights = calculateNights(booking.checkInDate, booking.checkOutDate);
    const amounts = computeBillAmounts({
      nights,
      roomPricePerNight: booking.pricePerNight,
      extraCharges,
      discount,
      taxRate,
    });
    const amountReceived = paymentStatus === 'paid' ? amounts.totalAmount : 0;
    const balance = roundMoney(amounts.totalAmount - amountReceived);

    return {
      id: `bill-${booking.id}`,
      invoiceNumber,
      invoiceDate,
      bookingId: booking.id,
      bookingCode: booking.bookingCode,
      bookingDate: booking.bookingDate,
      guestId: booking.guestId,
      guestName: booking.guestName,
      guestPhone: booking.guestPhone,
      guestAddress: booking.guestAddress,
      gender: booking.gender,
      numPersons: booking.numPersons,
      bookedThrough: booking.bookedThrough,
      bookedThroughOther: booking.bookedThroughOther,
      bookingType: booking.bookingType,
      placeOfSupply: settings.placeOfSupply,
      roomNumber: booking.roomNumber,
      roomType: booking.roomType,
      checkInDate: booking.checkInDate,
      checkInTime: booking.checkInTime,
      checkOutDate: booking.checkOutDate,
      checkOutTime: booking.checkOutTime,
      roomPricePerNight: booking.pricePerNight,
      extraCharges,
      ...amounts,
      amountReceived,
      balance,
      previousBalance: 0,
      currentBalance: balance,
      paymentStatus,
      paidAt: paymentStatus === 'paid' ? invoiceDate : undefined,
      updatedAt: nowISO,
    };
  };

  const bills: Bill[] = [
    mkBill(bookings[0], 851, addDaysISO(today, -1), [], 0, defaultTax, 'paid'),
    mkBill(
      bookings[1],
      852,
      addDaysISO(today, -2),
      [{ id: 'ex-1', description: 'Room service — Dinner', amount: 600 }],
      0,
      defaultTax,
      'unpaid',
    ),
    mkBill(bookings[2], 853, addDaysISO(today, -1), [], 0, defaultTax, 'unpaid'),
    mkBill(bookings[3], 854, addDaysISO(today, -1), [], 500, defaultTax, 'paid'),
    mkBill(bookings[4], 855, today, [], 0, defaultTax, 'unpaid'),
    mkBill(bookings[5], 856, today, [], 0, defaultTax, 'unpaid'),
    mkBill(bookings[6], 857, today, [], 0, defaultTax, 'unpaid'),
  ];

  // Hydrate initial previousBalance / currentBalance for returning guests
  const activeBills = bills.filter((b) => {
    const bk = bookings.find((x) => x.id === b.bookingId);
    return bk && bk.status !== 'cancelled';
  });
  for (const bill of bills) {
    const prev = activeBills
      .filter(
        (other) =>
          other.id !== bill.id &&
          other.guestPhone === bill.guestPhone &&
          other.invoiceDate <= bill.invoiceDate &&
          other.invoiceNumber < bill.invoiceNumber &&
          other.balance > 0,
      )
      .reduce((sum, other) => sum + other.balance, 0);
    bill.previousBalance = roundMoney(prev);
    bill.currentBalance = roundMoney(bill.previousBalance + bill.balance);
  }

  return {
    users,
    rooms,
    guests,
    bookings,
    bills,
    settings,
    invoiceSeqByFY: { [currentFY]: 858 },
    usedInvoiceNumbers,
    bookingSeq: 1008,
  };
}
