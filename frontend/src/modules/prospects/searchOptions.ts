// Choices offered by the "New prospect search" form.
import {
  Briefcase,
  Building2,
  Car,
  Coffee,
  Dumbbell,
  Factory,
  GraduationCap,
  Hammer,
  Hotel,
  Landmark,
  Laptop,
  type LucideIcon,
  Megaphone,
  Scale,
  Scissors,
  Stethoscope,
  Truck,
} from 'lucide-react'
import type { CompanySize, ProspectCountry } from '@/api/prospects'

export const COUNTRY: Record<ProspectCountry, string> = { IN: 'India', AE: 'UAE', US: 'United States' }
export const SIZES: CompanySize[] = ['1-10', '11-50', '51-200', '201-1000', '1000+']
export const AMOUNTS = [10, 25, 50, 100, 200]

/** Business types people search for most. Each keyword is one the open-data search understands. */
export const INDUSTRIES: { label: string; icon: LucideIcon; keywords: string[] }[] = [
  { label: 'Dentists & clinics', icon: Stethoscope, keywords: ['dentist', 'clinic'] },
  { label: 'Restaurants & cafes', icon: Coffee, keywords: ['restaurant', 'cafe'] },
  { label: 'Real estate', icon: Building2, keywords: ['real estate', 'builder'] },
  { label: 'CA & accountants', icon: Landmark, keywords: ['chartered accountant', 'tax consultant'] },
  { label: 'Law firms', icon: Scale, keywords: ['lawyer', 'law firm'] },
  { label: 'IT & software', icon: Laptop, keywords: ['it company', 'software'] },
  { label: 'Marketing agencies', icon: Megaphone, keywords: ['marketing agency', 'advertising'] },
  { label: 'Schools & coaching', icon: GraduationCap, keywords: ['school', 'coaching'] },
  { label: 'Gyms & fitness', icon: Dumbbell, keywords: ['gym', 'fitness'] },
  { label: 'Salons & spas', icon: Scissors, keywords: ['salon', 'spa'] },
  { label: 'Hotels', icon: Hotel, keywords: ['hotel', 'guest house'] },
  { label: 'Manufacturers', icon: Factory, keywords: ['manufacturer', 'factory'] },
  { label: 'Logistics', icon: Truck, keywords: ['logistics', 'courier'] },
  { label: 'Car dealers & garages', icon: Car, keywords: ['car dealer', 'car repair'] },
  { label: 'Construction & interiors', icon: Hammer, keywords: ['construction', 'interior designer'] },
  { label: 'Consultants', icon: Briefcase, keywords: ['consulting', 'recruitment'] },
]

export const CITIES: Record<ProspectCountry, string[]> = {
  IN: ['Mumbai', 'Delhi', 'Bengaluru', 'Hyderabad', 'Pune', 'Chennai', 'Kolkata', 'Ahmedabad', 'Jaipur', 'Kochi'],
  AE: ['Dubai', 'Abu Dhabi', 'Sharjah', 'Ajman', 'Ras Al Khaimah'],
  US: ['New York', 'Los Angeles', 'Chicago', 'Houston', 'Austin', 'San Francisco', 'Miami', 'Seattle'],
}

export const PROMPT_EXAMPLES = [
  'CA firms in Bengaluru with 11-50 employees',
  'Restaurants in Dubai and Sharjah, reach the owner',
  'Marketing agencies in Hyderabad hiring for sales, 25 companies',
]
