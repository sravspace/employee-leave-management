from django.shortcuts import render


def application(request):
    return render(request, 'leaves/app.html')
