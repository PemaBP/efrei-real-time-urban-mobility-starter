pipeline {
    agent any

    options {
        timestamps()
        timeout(time: 30, unit: 'MINUTES')
        buildDiscarder(logRotator(numToKeepStr: '10'))
    }

    environment {
        IMAGE_PREFIX = 'pemabp/urban-mobility'
    }

    stages {
        stage('Checkout') {
            steps {
                checkout scm
                script {
                    env.TAG = sh(script: 'git rev-parse --short HEAD', returnStdout: true).trim()
                }
                echo "Commit analysé et construit : ${env.TAG}"
            }
        }

        stage('Préparation') {
            steps {
                sh '''
                    python3 -m venv .venv-ci
                    . .venv-ci/bin/activate
                    pip install --upgrade pip
                    pip install -r requirements-dev.txt
                '''
            }
        }

        stage('Tests') {
            steps {
                sh '''
                    . .venv-ci/bin/activate
                    mkdir -p reports
                    pytest --cov=backend --cov=data_pipeline --cov=starter \
                           --cov-report=xml:coverage.xml --cov-report=term \
                           --cov-fail-under=80 \
                           --junitxml=reports/junit.xml
                '''
            }
            post {
                always {
                    junit allowEmptyResults: true, testResults: 'reports/junit.xml'
                }
            }
        }

        stage('Analyse qualité') {
            steps {
                withSonarQubeEnv('sonarqube') {
                    sh 'sonar-scanner -Dsonar.projectVersion=$TAG'
                }
                timeout(time: 5, unit: 'MINUTES') {
                    waitForQualityGate abortPipeline: true
                }
            }
        }

        stage('Build Docker') {
            steps {
                sh '''
                    for c in api pipeline dashboard; do
                        docker build -f docker/Dockerfile.$c \
                            -t $IMAGE_PREFIX-$c:$TAG \
                            -t $IMAGE_PREFIX-$c:latest .
                    done
                '''
            }
        }

        stage('Publication Docker Hub') {
            steps {
                withCredentials([usernamePassword(credentialsId: 'dockerhub-creds',
                                                  usernameVariable: 'DH_USER',
                                                  passwordVariable: 'DH_TOKEN')]) {
                    sh '''
                        echo "$DH_TOKEN" | docker login -u "$DH_USER" --password-stdin
                        for c in api pipeline dashboard; do
                            docker push $IMAGE_PREFIX-$c:$TAG
                            docker push $IMAGE_PREFIX-$c:latest
                        done
                        docker logout
                    '''
                }
            }
        }

        // Déploiement et vérification : ajoutés aux étapes 6-7 (VM K3s + SSH)
    }

    post {
        always {
            sh 'docker logout || true'
        }
        success {
            echo "Pipeline OK : images ${env.IMAGE_PREFIX}-*:${env.TAG} publiées"
        }
    }
}