import requests
import json
headers = {
    'Content-Type': 'application/json',
}
response = requests.post('https://api.aftership.com/postmen/v3/labels', headers=headers, json={"shipment":{"ship_to":{"city":"Salt Lake City","state":"UT","phone":"123456789","email":"test@test.com","street1":"230 W 200 S LBBY","country":"USA","postal_code":"84101","contact_name":"AfterShip Shipping","company_name":"AfterShip Shipping"},"parcels":[{"box_type":"custom","dimension":{"width":10,"height":10,"depth":10,"unit":"cm"},"items":[{"description":"Food Bar","quantity":1,"price":{"currency":"USD","amount":100},"item_id":"1234567","origin_country":"CHN","weight":{"unit":"kg","value":1},"sku":"imac2014","hs_code":"100630","return_reason":"too big"}],"description":"Food XS","weight":{"unit":"kg","value":1}}],"ship_from":{"city":"Salt Lake City","state":"UT","phone":"123456789","email":"test@test.com","street1":"230 W 200 S LBBY","country":"USA","postal_code":"84101","contact_name":"AfterShip Shipping","company_name":"AfterShip Shipping"}},"paper_size":"4x6","references":["refernce1"],"is_document":False,"service_type":"usps-discounted_express_mail","custom_fields":{"ship_code":"01"},"return_shipment":False,"shipper_account":{"id":"3ba41ff5-59a7-4ff0-8333-64a4375c7f21"}})
# Check HTTP status code
print("Status Code:", response.status_code)

# Fetch JSON response
data = response.json()

# Print complete response
print(data)