def main():
    limit = 10000000
    is_prime = []
    i = 0
    while i < limit:
        is_prime.append(True)
        i = i + 1

    count = 0
    n = 2
    while n < limit:
        if is_prime[n]:
            count = count + 1
            multiple = n * n
            while multiple < limit:
                is_prime[multiple] = False
                multiple = multiple + n
        n = n + 1
    print(count)


main()
