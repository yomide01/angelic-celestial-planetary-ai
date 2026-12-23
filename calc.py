def calculate_payback():
    # Solar system cost range (₦)
    solar_costs = {
        "Entry-level (Jiji)": 490000,
        "Premium (Solepower)": 705000,
        "Mid-point": (490000 + 705000) / 2
    }
    
    # Petrol price range (₦ / litre)
    petrol_prices = {
        "Low (NNPC Lagos)": 1149,
        "High (NNPC Lagos)": 1205
    }
    
    # Generator fuel consumption range (litres / hour)
    fuel_consumption = {
        "Low": 0.5,
        "High": 0.8,
        "Mid": 0.65
    }
    
    hours_per_day = 5
    days_per_month = 30.4375  # average days in a month (365.25 / 12)
    hours_per_month = hours_per_day * days_per_month
    
    print(f"Operating hours per month: {hours_per_month:.1f} hours ({hours_per_day} hrs/day)")
    print("-" * 60)
    
    results = []
    
    for s_name, s_cost in solar_costs.items():
        print(f"\n--- Solar System Cost: ₦{s_cost:,.2f} ({s_name}) ---")
        for p_name, p_price in petrol_prices.items():
            for f_name, f_rate in fuel_consumption.items():
                litres_per_month = f_rate * hours_per_month
                monthly_fuel_cost = litres_per_month * p_price
                payback_months = s_cost / monthly_fuel_cost
                
                print(f"Petrol @ ₦{p_price}/L, Consumption @ {f_rate} L/h ({f_name}):")
                print(f"  Monthly fuel cost: ₦{monthly_fuel_cost:,.2f}")
                print(f"  Payback period: {payback_months:.1f} months ({payback_months/12:.2f} years)")
                
                results.append({
                    "solar_name": s_name,
                    "solar_cost": s_cost,
                    "petrol_price": p_price,
                    "consumption": f_rate,
                    "monthly_cost": monthly_fuel_cost,
                    "payback_months": payback_months
                })
                
    # Best and worst case scenarios
    min_solar = 490000
    max_solar = 705000
    
    min_petrol_cost = 0.5 * 1149 * hours_per_month  # 0.5 L/h, ₦1149/L
    max_petrol_cost = 0.8 * 1205 * hours_per_month  # 0.8 L/h, ₦1205/L
    
    print("\n" + "="*60)
    print("SUMMARY EXTREMES:")
    print(f"Fastest Payback (Min Solar ₦490k, Max Fuel Cost ₦{max_petrol_cost:,.2f}/mo): {min_solar / max_petrol_cost:.1f} months")
    print(f"Slowest Payback (Max Solar ₦705k, Min Fuel Cost ₦{min_petrol_cost:,.2f}/mo): {max_solar / min_petrol_cost:.1f} months")

if __name__ == "__main__":
    calculate_payback()
