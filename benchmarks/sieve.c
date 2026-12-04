#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>

int main(void) {
    long long limit = 10000000;
    bool *is_prime = malloc(limit);
    for (long long i = 0; i < limit; i++) is_prime[i] = true;

    long long count = 0;
    for (long long n = 2; n < limit; n++) {
        if (is_prime[n]) {
            count++;
            for (long long multiple = n * n; multiple < limit; multiple += n) is_prime[multiple] = false;
        }
    }
    printf("%lld\n", count);
    free(is_prime);
}
