# This is my first Python assignment. I am learning Python programming language.
#Author: Mitchell Hadeed
#Date: 8/25/2026

name = input("What is your name? ")
print("Hello, " + name + "!")

id = 1327250
print(f'My student ID is: {id:08d}')
print(f"My student ID with two decimals: {id:.2f}")
print(f"My student ID in binary: {id:b}")
print(f"My student ID in hexadecimal: {id:#x}")

# Extract the first digit using //
first = id // 1000000

# Extract the last digit using %
last = id % 10

# Add the first and last digits
print(f"First digit: {first}")
print(f"Last digit: {last}")
print(f"First + last = {first + last}")